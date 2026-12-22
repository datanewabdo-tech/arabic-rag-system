"""Inventory performance inside the API process (read-only)."""

from __future__ import annotations

import time

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV
from app.ssb.query import compute

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)

t0 = time.perf_counter()
inv = INV.build_inventory(session, [4], storage)
first = time.perf_counter() - t0
t0 = time.perf_counter()
_ = INV.build_inventory(session, [4], storage)
second = time.perf_counter() - t0
q = "Show all available MMSI numbers."
t0 = time.perf_counter()
r = compute(q, "en", [4], session, storage)
answer = time.perf_counter() - t0
print(
    f"build_cold_s={first:.3f} build_warm_s={second:.3f} "
    f"answer_total_s={answer:.3f} identities={len(inv.identities)} "
    f"observations={len(inv.observations)} answer_chars={len(r.text) if r else 0}"
)
