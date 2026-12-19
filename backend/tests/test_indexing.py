"""Chunking, enrichment client (cache / breaker / counting), sparse vectors, Qdrant index
and the full pipeline's versioning behaviour.

The full-pipeline test uses a tiny deterministic embedder and stub OCR because it checks
orchestration and index state (promotion, deletion of superseded points, permissions in the
payload). Real-model quality is measured on the corpus (eval reports).
"""

from __future__ import annotations

import hashlib
import itertools
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import httpx2
import pytest
from openai import APIStatusError

from app.core.settings import Settings
from app.ingestion.chunking import chunk_unit, split_sentences
from app.ingestion.enrich import Breaker, EnrichmentClient
from app.retrieval.sparse import document_vector, query_vector, token_id


def words(text: str) -> int:
    return len(text.split())


# --------------------------------------------------------------------------- chunking
def test_split_sentences_arabic_english() -> None:
    text = "برئاسة م. خالد العمري. بلغت 1.2 مليون ريال؟ نعم! Eng. Khalid agreed. سطر\nسطر آخر؛ ثم"
    assert split_sentences(text) == [
        "برئاسة م. خالد العمري.",
        "بلغت 1.2 مليون ريال؟",
        "نعم!",
        "Eng. Khalid agreed.",
        "سطر",
        "سطر آخر؛",
        "ثم",
    ]


def test_chunks_respect_target_overlap_and_headings() -> None:
    sentences = [f"الجملة رقم {i} تتحدث عن موضوع مهم جدا." for i in range(30)]
    unit = {
        "heading_path": "الدليل > القسم",
        "blocks": [
            {"kind": "heading", "text": "القسم"},
            {"kind": "paragraph", "text": " ".join(sentences)},
        ],
    }
    drafts = chunk_unit(unit, words, target=40, overlap=1, parent_tokens=100)
    children = [d for d in drafts if d.kind == "child"]
    parents = [d for d in drafts if d.kind == "parent"]
    assert children[0].text.startswith("القسم\n")  # heading kept with its content
    assert all(c.tokens <= 40 for c in children)
    for a, b in itertools.pairwise(children):  # one sentence of overlap
        assert a.text.split("\n")[-1] == b.text.split("\n")[0]
    assert len(parents) >= 2 and all(p.tokens <= 100 + 40 for p in parents)
    assert {c.parent_index for c in children} == set(range(len(parents)))


def test_small_table_never_split_large_table_repeats_header() -> None:
    small = {"kind": "table", "rows": [["أ", "ب"], ["1", "2"]], "header_rows": 1}
    drafts = chunk_unit(
        {"heading_path": None, "blocks": [small]}, words, target=40, overlap=1, parent_tokens=200
    )
    assert [d.is_table for d in drafts if d.kind == "child"] == [True]
    big = {
        "kind": "table",
        "header_rows": 1,
        "rows": [["المدينة", "العدد"]] + [[f"مدينة {i}", str(i)] for i in range(40)],
    }
    kids = [
        d
        for d in chunk_unit(
            {"heading_path": None, "blocks": [big]}, words, target=40, overlap=1, parent_tokens=500
        )
        if d.kind == "child"
    ]
    assert len(kids) > 1 and all(k.text.startswith("| المدينة | العدد |") for k in kids)


def test_typed_table_rows_repeat_column_names() -> None:
    block = {
        "kind": "table",
        "rows": [["المدينة", "العدد"], ["الرياض", "5"], ["جدة", "3"]],
        "tables": [
            {
                "table": "t",
                "columns": ["المدينة", "العدد", "is_total_row"],
                "first_data_row": 1,
                "caption": ["تقرير"],
            }
        ],
    }
    kids = [
        d
        for d in chunk_unit(
            {"heading_path": "s", "blocks": [block]}, words, target=40, overlap=0, parent_tokens=100
        )
        if d.kind == "child"
    ]
    assert kids[0].text == "تقرير\nالمدينة: الرياض | العدد: 5\nالمدينة: جدة | العدد: 3"


def test_line_ranges_follow_blocks() -> None:
    blocks = [
        {"kind": "paragraph", "text": f"line {i}.", "line_start": i, "line_end": i}
        for i in range(1, 21)
    ]
    kids = [
        d
        for d in chunk_unit(
            {"heading_path": None, "blocks": blocks}, words, target=6, overlap=0, parent_tokens=100
        )
        if d.kind == "child"
    ]
    assert (kids[0].line_start, kids[0].line_end) == (1, 3)
    assert kids[-1].line_end == 20


# --------------------------------------------------------------------------- sparse
def test_sparse_vectors_use_normalised_tokens() -> None:
    d_idx, d_val = document_vector("الإجازة السنوية مدتها ٣٠ يوماً", avg_len=10)
    q_idx, _ = query_vector("الاجازه السنويه 30")
    assert set(q_idx) <= set(d_idx) and all(v > 0 for v in d_val)
    assert token_id("الاجازه") == token_id("الاجازه")


# --------------------------------------------------------------------------- enrichment
class _Resp:
    def __init__(self, text: str) -> None:
        self.choices = [type("C", (), {"message": type("M", (), {"content": text})()})()]
        self.usage = type("U", (), {"prompt_tokens": 11, "completion_tokens": 5})()


class _FakeOpenAI:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes, self.calls = outcomes, 0
        self.chat = type("Chat", (), {"completions": self})()

    def create(self, **kwargs: Any) -> Any:
        self.calls += 1
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return _Resp(out)


def _status_error(code: int, body: Any = None) -> APIStatusError:
    req = httpx2.Request("POST", "https://x/v1/chat/completions")
    return APIStatusError("err", response=httpx2.Response(code, request=req), body=body)


class _Session:
    """Minimal stand-in for the llm_cache table."""

    def __init__(self) -> None:
        self.rows: dict[str, Any] = {}

    def get(self, _model: Any, key: str) -> Any:
        return self.rows.get(key)

    def execute(self, stmt: Any) -> None:
        """Record an ``INSERT ... ON CONFLICT DO NOTHING`` (the real write path)."""
        from types import SimpleNamespace

        values = stmt.compile().params
        self.rows.setdefault(values["key"], SimpleNamespace(**values))


def _client(monkeypatch: pytest.MonkeyPatch, outcomes: list[Any]) -> tuple[Any, _FakeOpenAI]:
    monkeypatch.setenv("ENRICH_MODEL", "m")
    monkeypatch.setenv("ENRICH_BASE_URL", "http://vllm:8000/v1")
    c = EnrichmentClient(Settings())
    fake = _FakeOpenAI(outcomes)
    c._client = fake
    return c, fake


def _prompt() -> Any:
    from app.generation.prompts import load_prompt

    return load_prompt("enrichment", "chunk_context", "v1")


VALUES = {"language": "Arabic", "title": "t", "heading_path": "h", "parent": "p", "chunk": "c"}


def test_enrichment_cache_hit_does_not_call(monkeypatch: pytest.MonkeyPatch) -> None:
    c, fake = _client(monkeypatch, ["وصف"])
    s, stats = _Session(), Counter[str]()
    assert c.complete(s, _prompt(), VALUES, stats).status == "ok"  # type: ignore[arg-type]
    again = c.complete(s, _prompt(), VALUES, stats)  # type: ignore[arg-type]
    assert again.status == "cached" and again.text == "وصف" and fake.calls == 1
    assert stats == Counter(
        {"llm_calls": 1, "llm_cache_hits": 1, "llm_prompt_tokens": 11, "llm_completion_tokens": 5}
    )


def test_payment_required_opens_breaker_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    c, fake = _client(monkeypatch, [_status_error(402)])
    s, stats = _Session(), Counter[str]()
    first = c.complete(s, _prompt(), VALUES, stats)  # type: ignore[arg-type]
    second = c.complete(s, _prompt(), {**VALUES, "chunk": "other"}, stats)  # type: ignore[arg-type]
    assert first.status == "failed" and "402" in (first.error or "")
    assert second.status == "skipped_unavailable" and fake.calls == 1
    assert stats["llm_failures"] == 1 and stats["llm_skipped_breaker_open"] == 1


def test_breaker_threshold_and_reset() -> None:
    b = Breaker(threshold=2, reset_s=0)
    b.failure("x", fatal=False)
    assert b.allow()
    b.failure("x", fatal=False)
    assert b.allow()  # reset_s=0: reopens immediately
    b.success()
    assert b.failures == 0


def test_enrichment_respects_remote_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.model_access import RemoteModelsDisabledError

    monkeypatch.setenv("ENRICH_PROVIDER", "remote")
    monkeypatch.setenv("ENRICH_BASE_URL", "https://router.example.com/v1")
    c = EnrichmentClient(Settings())
    res = c.complete(_Session(), _prompt(), VALUES, Counter())  # type: ignore[arg-type]
    assert res.status == "failed" and RemoteModelsDisabledError.__name__ in (res.error or "")


def test_status_values_fit_column() -> None:
    for status in ("ok", "cached", "failed", "skipped_unavailable", "disabled", "pending"):
        assert len(status) <= 32


# --------------------------------------------------------------------------- Qdrant + pipeline
class TinyEmbedder:
    """Deterministic 8-dim vectors (hash of text) - for index/orchestration tests only."""

    name, dim = "tiny", 8

    def count_tokens(self, text: str) -> int:
        return len(text.split())

    def embed(self, texts: Any) -> list[list[float]]:
        out = []
        for t in texts:
            h = hashlib.sha256(t.encode()).digest()
            v = [b / 255 + 0.01 for b in h[:8]]
            n = sum(x * x for x in v) ** 0.5
            out.append([x / n for x in v])
        return out


class _Scalars:
    def __init__(self, items: list[Any]) -> None:
        self.items = items

    def all(self) -> list[Any]:
        return self.items


class _PointsSession:
    """Just enough Session for version_points: one document, its units and chunks."""

    def __init__(self, doc: Any, units: list[Any], chunks: list[Any]) -> None:
        self.doc, self.units, self.chunks = doc, units, chunks

    def get(self, model: Any, pk: Any) -> Any:
        return self.doc

    def scalar(self, stmt: Any) -> int:
        return int(any(u.needs_review for u in self.units))

    def scalars(self, stmt: Any) -> _Scalars:
        return _Scalars(self.chunks)


def test_version_points_review_ok_follows_units_not_status() -> None:
    """review_ok is stamped while the version is EMBEDDING: it must use unit flags."""
    from types import SimpleNamespace

    from app.db.models import ChunkKind
    from app.ingestion.stages.indexing import version_points

    vid = uuid.uuid4()
    doc = SimpleNamespace(
        id=uuid.uuid4(),
        document_key="ssb:test:doc",
        deleted_at=None,
        roles=[SimpleNamespace(id=7)],
    )
    version = SimpleNamespace(
        id=vid,
        document_id=doc.id,
        is_latest=True,
        file_name="news.txt.txt",
        file_type="txt",
    )
    chunk = SimpleNamespace(
        id=uuid.uuid4(),
        kind=ChunkKind.CHILD,
        ordinal=1,
        context_header="News",
        description=None,
        text="A story about LLM compute.",
        page=None,
        slide=None,
        sheet=None,
        heading_path=None,
        language="en",
        parent_id=None,
        quality_score=1.0,
        line_start=1,
        line_end=2,
        is_table=False,
        description_status="disabled",
    )
    unit = SimpleNamespace(needs_review=False)
    points = version_points(
        _PointsSession(doc, [unit], [chunk]), Settings(), version, TinyEmbedder()
    )
    assert points[0]["payload"]["review_ok"] is True
    unit.needs_review = True
    points = version_points(
        _PointsSession(doc, [unit], [chunk]), Settings(), version, TinyEmbedder()
    )
    assert points[0]["payload"]["review_ok"] is False


@pytest.fixture
def qdrant_index() -> Any:
    from qdrant_client import QdrantClient

    from app.retrieval.index import QdrantIndex

    client = QdrantClient(url="http://localhost:6333", timeout=5)
    try:
        client.get_collections()
    except Exception:
        pytest.skip("Qdrant not reachable (run `make up`)")
    name = f"test_{uuid.uuid4().hex[:8]}"
    idx = QdrantIndex(client, f"{name}_alias", name, TinyEmbedder.dim)
    idx.ensure()
    yield idx
    client.delete_collection(name)


def test_full_pipeline_versioning_and_index(
    db_settings: Any, tmp_path: Path, qdrant_index: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qdrant_client import models

    from app.ingestion.stages.finalize import FinalizeStage
    from app.ingestion.stages.indexing import ChunkStage, EmbedStage, EnrichStage, promote_in_index
    from app.ingestion.stages.parse import ParseStage
    from app.ingestion.stages.quality import QualityStage
    from app.ingestion.stages.tables import TablesStage
    from tests.test_ingestion_foundation import _pipeline, _register
    from tests.test_quality import StubOCR

    monkeypatch.setenv("ENRICH_ENABLED", "false")
    settings = Settings()
    settings.storage_root = db_settings.storage_root
    emb = TinyEmbedder()
    stages = [
        ParseStage(),
        QualityStage(lambda: StubOCR(""), lambda: None),
        TablesStage(),
        ChunkStage(emb),
        EnrichStage(EnrichmentClient(settings)),
        EmbedStage(emb, qdrant_index),
        FinalizeStage(promote_in_index(qdrant_index)),
    ]
    ids = []
    for i, text in enumerate(
        ["الإصدار الأول: الإجازة 21 يوماً.", "الإصدار الثاني: الإجازة 30 يوماً."]
    ):
        src = tmp_path / "in" / f"policy_v{i + 1}.txt"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(text, "utf-8")
        r = _register(db_settings, src, "policy")
        assert _pipeline(db_settings, stages).run(r.version_id).value == "ready"
        ids.append(r.version_id)
    v1, v2 = ids
    assert qdrant_index.count_version(v1) == 0  # superseded version removed from the index
    assert qdrant_index.count_version(v2) == 1
    hits = qdrant_index.client.query_points(
        qdrant_index.alias,
        query=emb.embed(["x"])[0],
        using="dense",
        limit=5,
        query_filter=models.Filter(
            must=[
                models.FieldCondition(key="is_latest", match=models.MatchValue(value=True)),
                models.FieldCondition(key="allowed_role_ids", match=models.MatchAny(any=[999])),
            ]
        ),
        with_payload=True,
    ).points
    assert hits == []  # a role without access sees nothing
    payload = qdrant_index.client.scroll(qdrant_index.collection, limit=1)[0][0].payload
    for key in (
        "chunk_id",
        "document_id",
        "version_id",
        "is_latest",
        "file_name",
        "file_type",
        "page",
        "slide",
        "sheet",
        "heading_path",
        "language",
        "allowed_role_ids",
        "parent_id",
        "created_at",
        "quality_score",
    ):
        assert key in payload
    assert payload["is_latest"] is True and payload["description_status"] == "disabled"
    # review_ok follows the units' authoritative review state, not the transient
    # EMBEDDING status the version has while its points are built.
    assert payload["review_ok"] is True


def test_failure_reason_carries_the_provider_message(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {"error": "Purchase pre-paid credits to continue using Inference Providers."}
    c, _fake = _client(monkeypatch, [_status_error(402, body)])
    r = c.complete(_Session(), _prompt(), VALUES, Counter())  # type: ignore[arg-type]
    assert r.error == "HTTP 402: Purchase pre-paid credits to continue using Inference Providers."
