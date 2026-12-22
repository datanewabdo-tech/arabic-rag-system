"""Inspect vessel-event meta for destination history (read-only)."""

from __future__ import annotations

import json

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import _vessels, load_ssb_tables

s = Settings()
session = sessionmaker(bind=get_engine(s))()
tables = load_ssb_tables(session, [4], LocalStorage(s.storage_root))
vessels = _vessels(tables)
lea = next(v for v in vessels if v.name == "MSC LEA II")
rows = [e for e in tables["events"]["rows"] if str(e.get("vessel_key")) == lea.key]
print("events for", lea.key, len(rows))
for e in sorted(rows, key=lambda r: str(r.get("occurred_at"))):
    print(e.get("kind"), e.get("occurred_at"), "| meta:", str(e.get("meta"))[:220])
tv = next(r for r in tables["vessels"]["rows"] if str(r.get("key")) == lea.key)
print("tracked-vessels:", {k: tv.get(k) for k in ("destination", "position_at", "last_seen_at", "lat", "lon", "eta", "origin_name")})
# a vessel with several destination changes
from collections import Counter
c = Counter()
for e in tables["events"]["rows"]:
    if e.get("kind") == "dest_changed":
        c[str(e.get("vessel_key"))] += 1
print("dest_changed per vessel top:", c.most_common(5))
