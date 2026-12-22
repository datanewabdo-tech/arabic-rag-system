"""Naive name -> (MMSI, IMO) pair variants to explain 8 names / 16 candidates."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)


def norm(v):
    if v in (None, ""):
        return None
    t = str(v).strip()
    return t[:-2] if t.endswith(".0") else t


def pairs_for(datasets):
    out = defaultdict(set)
    for src in INV.load_source_rows(session, [4], storage, datasets=set(datasets)):
        row = src["row"]
        name = INV.normalize_name(row.get("name") or row.get("ship"))[1]
        if not name:
            continue
        pair = (norm(row.get("mmsi")), norm(row.get("imo")))
        if pair != (None, None):
            out[name].add(pair)
    return out


for label, ds in (
    ("tracked+sightings+area", ("tracked-vessels", "ship-sightings", "area-contacts")),
    ("tracked+sightings+area+ais", ("tracked-vessels", "ship-sightings", "area-contacts", "ais-contacts")),
):
    pairs = pairs_for(ds)
    multi = {n: v for n, v in pairs.items() if len(v) > 1}
    print(f"{label}: names with >1 (mmsi, imo) pair = {len(multi)}, pairs = {sum(len(v) for v in multi.values())}")
    for n in sorted(multi):
        print("  -", n, sorted(multi[n]))
