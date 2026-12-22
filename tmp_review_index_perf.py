"""Identity-index cache micro-benchmark (read-only)."""

from __future__ import annotations

import statistics
import time

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)
INV._NAME_INDEX_CACHE.clear()

t = time.perf_counter()
INV.name_identity_index(session, [4], storage)
cold = time.perf_counter() - t
cached = []
for _ in range(10):
    t = time.perf_counter()
    INV.name_identity_index(session, [4], storage)
    cached.append(time.perf_counter() - t)
uncached = []
for _ in range(5):
    INV._NAME_INDEX_CACHE.clear()
    t = time.perf_counter()
    INV.name_identity_index(session, [4], storage)
    uncached.append(time.perf_counter() - t)
print(
    {
        "cold_s": round(cold, 4),
        "cached_p50_s": round(statistics.median(cached), 5),
        "cached_max_s": round(max(cached), 5),
        "uncached_p50_s": round(statistics.median(uncached), 4),
        "uncached_max_s": round(max(uncached), 4),
        "speedup": round(statistics.median(uncached) / max(statistics.median(cached), 1e-6), 1),
    }
)
