"""Live probes for Phase 3.1.2 (read-only, deterministic layer)."""

from __future__ import annotations

import time

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import compute

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)
QUESTIONS = [
    ("en", "How many news records are in the original SSB system?"),
    ("ar", "كم عدد سجلات الأخبار في النظام الأصلي؟"),
    ("en", "How many drone records are in the upstream source?"),
    ("en", "Which vessel records are ambiguous?"),
    ("ar", "ما السجلات الغامضة في بيانات السفن؟"),
    ("en", "Which vessels were observed near each other?"),
    ("en", "Which other vessels were nearby at compatible times?"),
    ("ar", "ما السفن التي رُصدت بالقرب من بعضها؟"),
    ("en", "Which vessels were near each other within 100 minutes and 50 km in the last 72 hours?"),
]
for lang, q in QUESTIONS:
    t0 = time.perf_counter()
    r = compute(q, lang, [4], session, storage)
    dt = time.perf_counter() - t0
    print("=" * 100)
    print(f"Q ({dt:.2f}s):", q)
    if r is None:
        print("RESULT: none")
    else:
        print("STATE:", r.answer_state or "-")
        print((r.text or "")[:1400])
