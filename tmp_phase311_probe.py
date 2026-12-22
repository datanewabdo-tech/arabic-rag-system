"""Live probes for Phase 3.1.1D/E (read-only: registry, tables and Qdrant reads)."""

from __future__ import annotations

from qdrant_client import QdrantClient
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.retrieval.search import point_counts_for_version
from app.services.storage import LocalStorage
from app.ssb.query import compute

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)
client = QdrantClient(url=s.qdrant.url, api_key=s.qdrant.api_key.get_secret_value() or None)


def verify(version_id: str) -> tuple[int, int]:
    return point_counts_for_version(client, s.qdrant.collection_alias, version_id)


QUESTIONS = [
    ("en", "Which documentation files are included in the SSB sample?"),
    ("ar", "ما هي الوثائق المتاحة في عينة SSB؟"),
    ("en", "Which vessels passed through the Suez Canal yesterday?"),
    ("en", "Where were the vessel events recorded? Show events yesterday."),
    ("en", "Which ship sightings were recorded today?"),
    ("en", "Is there GNSS interference right now?"),
    ("en", "What contact records exist for December 2026?"),
    ("en", "Which map events were recorded in 2025?"),
    ("en", "Show AIS fixes on 2026-01-01"),
    ("en", "Show AIS fixes on 2026-12-10"),
]
for lang, q in QUESTIONS:
    r = compute(q, lang, [4], session, storage, verify_points=verify)
    print("=" * 100)
    print("Q:", q)
    if r is None:
        print("RESULT: none")
    else:
        print("STATE:", r.answer_state or "-")
        print((r.text or "")[:1200])
