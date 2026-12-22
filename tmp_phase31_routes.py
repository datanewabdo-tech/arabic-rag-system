"""Probe the Phase 3.1 deterministic routes (read-only, no LLM)."""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import compute

QUESTIONS = [
    ("en", "Which ports did MSC LEA II visit?"),
    ("en", "Where was this vessel observed?"),
    ("en", "Which locations did the vessel visit during December?"),
    ("en", "Which events occurred near these coordinates?"),
    ("en", "Which events occurred near MSC LEA II's position?"),
    ("en", "Find maritime events within 50 km of 31.9, 34.4"),
    ("en", "How many events of each type occurred?"),
    ("en", "Show the number of destination changes and other event types."),
    ("en", "Which categories have the highest number of observations?"),
    ("en", "How many SSB records were ingested in total?"),
    ("en", "How many SSB documents are available?"),
    ("en", "Which documentation files are included in the SSB sample?"),
    ("en", "What documentation describes the datasets?"),
    ("en", "Which vessels passed through the Suez Canal yesterday?"),
    ("en", "What caused the AIS gap of MSC LEA II?"),
    ("en", "Which MMSI belongs to the vessel named in this news item?"),
    ("en", "What is the vessel with MMSI 123456789?"),
    ("en", "What is the vessel with IMO 1234570?"),
    ("en", "What is the vessel with MMSI ٦٣٦٠١٨٣٢٥?"),
    ("ar", "اعرض جميع أسماء السفن المتاحة في بيانات SSB."),
    ("ar", "ما هي الوثائق المتاحة في عينة SSB؟"),
    ("ar", "كم عدد سجلات SSB التي تم إدخالها إجمالًا؟"),
    ("ar", "اعرض أحداث السفينة MSC LEA II بالقرب من موقعها."),
    ("ar", "ما سبب الفجوة في بيانات AIS للسفينة MSC LEA II؟"),
]


def main() -> int:
    s = Settings()
    session = sessionmaker(bind=get_engine(s))()
    storage = LocalStorage(s.storage_root)
    for lang, q in QUESTIONS:
        r = compute(q, lang, [4], session, storage)
        print("=" * 100)
        print("Q:", q)
        if r is None:
            print("RESULT: none (falls through)")
        else:
            print("SRC:", r.source_file, "| SQL:", r.sql[:140])
            print((r.text or "")[:600])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
