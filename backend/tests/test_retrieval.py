"""Retrieval: permission and is_latest filters run inside Qdrant (non-negotiable #1)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.core.settings import Settings
from app.retrieval.index import QdrantIndex
from app.retrieval.search import Retriever, permission_filter
from app.retrieval.sparse import document_vector

DIM = 8


class _Embedder:
    name, dim = "fake", DIM

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * (DIM - 1) for _ in texts]  # everything equally similar

    def count_tokens(self, text: str) -> int:
        return len(text.split())


class _Reranker:
    name = "fake"

    def __init__(self, scores: dict[str, float]) -> None:
        self.scores = scores

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        return [self.scores.get(p.split()[0], 0.5) for p in passages]


@pytest.fixture
def qdrant_index() -> Any:
    from qdrant_client import QdrantClient

    s = Settings()
    try:
        client = QdrantClient(url=s.qdrant.url, timeout=5)
        client.get_collections()
    except Exception:
        pytest.skip("Qdrant not reachable (run `make up`)")
    name = f"test_perm_{uuid.uuid4().hex[:8]}"
    index = QdrantIndex(client, name + "_alias", name, DIM)
    index.ensure()
    yield client, index
    client.delete_collection(name)


def _point(text: str, roles: list[int], latest: bool) -> dict[str, Any]:
    idx, vals = document_vector(text, 10)
    pid = uuid.uuid4()
    return {
        "id": pid,
        "dense": [1.0] + [0.0] * (DIM - 1),
        "sparse_indices": idx,
        "sparse_values": vals,
        "payload": {
            "chunk_id": str(pid),
            "document_id": "d",
            "version_id": str(pid),
            "is_latest": latest,
            "file_name": text.split()[0] + ".pdf",
            "allowed_role_ids": roles,
            "text": text,
            "context_header": "",
        },
    }


def test_permission_and_latest_filters_inside_qdrant(qdrant_index: Any) -> None:
    client, index = qdrant_index
    index.upsert(
        [
            _point("public سياسة الإجازة 30 يوماً", [1, 2, 3], True),
            _point("salary سلم الرواتب للمرتبة B", [2, 3], True),  # hr, executive
            _point("restructuring دمج الإدارات 2027", [3], True),  # executive only
            _point("old_policy سياسة الإجازة 21 يوماً", [1, 2, 3], False),  # superseded version
        ]
    )
    s = Settings()
    r = Retriever(s, client, _Embedder(), None, lambda: None, collection=index.alias)  # type: ignore[arg-type,return-value]
    seen = {
        roles: {
            h.file_name
            for h in r.search(
                "سياسة الإجازة الرواتب دمج", list(roles), expand=False, top_k=10
            ).candidates
        }
        for roles in [(1,), (2,), (3,), (1, 2)]
    }
    assert seen[(1,)] == {"public.pdf"}
    assert seen[(2,)] == {"public.pdf", "salary.pdf"}
    assert seen[(3,)] == {"public.pdf", "salary.pdf", "restructuring.pdf"}
    assert seen[(1, 2)] == {"public.pdf", "salary.pdf"}
    assert all("old_policy.pdf" not in v for v in seen.values())
    # no roles: nothing (never "no filter")
    assert r.search("سياسة", [], expand=False).candidates == []


def test_threshold_gives_not_found(qdrant_index: Any) -> None:
    client, index = qdrant_index
    index.upsert([_point("public سياسة الإجازة", [1], True)])
    r = Retriever(
        Settings(),
        client,
        _Embedder(),
        _Reranker({"public": 0.02}),
        lambda: None,
        collection=index.alias,
    )  # type: ignore[arg-type,return-value]
    res = r.search("ما راتب المدير العام؟", [1], min_score=0.1, expand=False)
    assert res.not_found and res.hits == [] and res.candidates


def test_filter_shape() -> None:
    f = permission_filter([2, 5])
    must = str(f.must)
    assert "is_latest" in must and "allowed_role_ids" in must and "review_ok" in must
    # An operator can opt needs_review documents back into retrieval.
    assert "review_ok" not in str(permission_filter([2, 5], include_needs_review=True))


def test_threshold_gates_query_not_each_hit(qdrant_index: Any) -> None:
    """Once the best hit passes min_score, a weaker second source is kept (compare)."""
    client, index = qdrant_index
    index.upsert(
        [
            _point("contract قيمة العقد", [1], True),
            _point("procedure حد الشراء المباشر", [1], True),
            _point("noise نص غير ذي صلة", [1], True),
        ]
    )
    r = Retriever(
        Settings(),
        client,
        _Embedder(),
        _Reranker({"contract": 0.7, "procedure": 0.05, "noise": 0.001}),
        lambda: None,
        collection=index.alias,
    )  # type: ignore[arg-type,return-value]
    res = r.search("قارن", [1], min_score=0.22, expand=False)
    assert [h.file_name for h in res.hits] == ["contract.pdf", "procedure.pdf"]


def test_cross_lingual_rescue_uses_translation(qdrant_index: Any) -> None:
    """Below the threshold, candidates are re-scored against the translated query."""
    client, index = qdrant_index
    index.upsert([_point("policy MFA is mandatory for remote access", [1], True)])

    class _ByQuery(_Reranker):
        def score(self, query: str, passages: Sequence[str]) -> list[float]:
            return [0.9 if query.startswith("When") else 0.03 for _ in passages]

    r = Retriever(
        Settings(), client, _Embedder(), _ByQuery({}), lambda: None, collection=index.alias
    )  # type: ignore[arg-type,return-value]
    r.translator = lambda q, lang: "When is MFA mandatory?"  # type: ignore[assignment]
    res = r.search("متى تكون المصادقة متعددة العوامل إلزامية؟", [1], min_score=0.22, expand=False)
    assert [h.file_name for h in res.hits] == ["policy.pdf"]
    assert "rescored against the translated query" in res.notes
