"""SSB sample reading and mapping to RAG documents (temporary fixture directory)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.ssb.sample import (
    SsbRecord,
    iter_documents,
    records_to_csv,
    sample_root,
)


def _record(i: int, kind: str = "news", text: str | None = None) -> dict:
    return {
        "id": f"obs:{kind}:{i}",
        "text": text or f"Headline {i}\nBody of record {i}",
        "metadata": {
            "collection": "observations",
            "kind": kind,
            "source": "Gulf News",
            "occurred_at": f"2026-11-{i % 28 + 1:02d}T10:00:00.000Z",
            "recorded_at": "2026-12-01T00:00:00.000Z",
            "lat": 12.5 if i % 2 else None,
            "lon": 45.5 if i % 2 else None,
            "theater": "houthi-saudi",
            "url": f"https://example.test/{i}",
        },
    }


@pytest.fixture
def fake_sample(tmp_path: Path) -> Path:
    root = tmp_path / "sample"
    root.mkdir()
    with (root / "documents.jsonl").open("w", encoding="utf-8") as fh:
        for i in range(10):
            fh.write(json.dumps(_record(i), ensure_ascii=False) + "\n")
        fh.write(json.dumps(_record(99, kind="gps", text="GPS cell 99"), ensure_ascii=False) + "\n")
    return root


def test_sample_root_validates(tmp_path: Path, fake_sample: Path) -> None:
    assert sample_root(fake_sample) == fake_sample
    with pytest.raises(FileNotFoundError):
        sample_root(tmp_path / "missing")


def test_iter_documents_filters_and_keeps_spread(fake_sample: Path) -> None:
    news = list(iter_documents(fake_sample, kinds=["news"]))
    assert len(news) == 10
    limited = list(iter_documents(fake_sample, kinds=["news"], limit=4))
    # evenly spaced over the whole set, not the first four
    assert [r.id for r in limited] == [news[i].id for i in (0, 2, 5, 7)]
    gps = list(iter_documents(fake_sample, kinds=["gps"]))
    assert [r.text for r in gps] == ["GPS cell 99"]


def test_record_identity_and_metadata() -> None:
    rec = SsbRecord("obs:news:1", "Original text\nسطر عربي", _record(1)["metadata"])
    assert rec.document_key == "ssb:obs:news:1"
    assert rec.file_name() == "obs_news_1.md"
    md = rec.markdown()
    # provenance header, then the original text unchanged
    assert md.startswith("SSB id: obs:news:1")
    assert "Original text\nسطر عربي" in md
    meta = rec.file_metadata()
    assert meta["corpus"] == "ssb"
    assert meta["ssb"]["id"] == "obs:news:1"
    assert meta["ssb"]["occurred_at"] and meta["ssb"]["source"] == "Gulf News"
    assert meta["ssb"]["lat"] == 12.5


def test_records_to_csv_flattens_metadata(tmp_path: Path) -> None:
    recs = [
        SsbRecord(f"map_event:{i}", "text", {"collection": "map_events", "lat": 1.0})
        for i in range(3)
    ]
    out = tmp_path / "t.csv"
    assert records_to_csv(recs, out) == 3
    header = out.read_text(encoding="utf-8").splitlines()[0]
    assert "id" in header and "collection" in header and "lat" in header


def test_parse_stage_keeps_registration_metadata(tmp_path: Path) -> None:
    """Registration provenance (corpus, SSB id) survives parsing."""
    import uuid
    from types import SimpleNamespace

    from app.core.settings import Settings
    from app.db.models import VersionStatus
    from app.ingestion.pipeline import StageContext
    from app.ingestion.stages.parse import ParseStage
    from app.services.storage import LocalStorage

    class _Session:
        def __init__(self) -> None:
            self.rows: list[object] = []

        def add(self, row: object) -> None:
            self.rows.append(row)

        def flush(self) -> None:
            pass

    storage = LocalStorage(tmp_path / "storage")
    src = tmp_path / "rec.txt"
    src.write_text("SSB id: obs:news:1\n\nOriginal text.", encoding="utf-8")
    key = storage.put_file(src, "originals/rec.txt")
    version = SimpleNamespace(
        id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        file_type="txt",
        storage_key=key,
        file_metadata={"corpus": "ssb", "ssb": {"id": "obs:news:1"}},
        status=VersionStatus.UPLOADED,
        status_reason=None,
        unit_count=None,
        processed_at=None,
    )
    ParseStage().run(
        StageContext(session=_Session(), settings=Settings(), storage=storage, version=version)
    )
    assert version.file_metadata["corpus"] == "ssb"
    assert version.file_metadata["ssb"]["id"] == "obs:news:1"
    assert "engine" in version.file_metadata
