"""Naive name -> identifier count over tracked vessels, sightings and area contacts."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV
from app.ssb import structured as S
from app.ssb.query import load_ssb_tables

s = Settings()
session = sessionmaker(bind=get_engine(s))()
tables = load_ssb_tables(session, [4], LocalStorage(s.storage_root))

values: dict[str, set[str]] = defaultdict(set)
rows_per_name: dict[str, int] = defaultdict(int)
for src in INV.load_source_rows(
    session, [4], LocalStorage(s.storage_root),
    datasets={"tracked-vessels", "ship-sightings", "area-contacts"},
):
    row = src["row"]
    name = INV.normalize_name(row.get("name") or row.get("ship"))[1]
    if not name:
        continue
    rows_per_name[name] += 1
    for col in ("mmsi", "imo", "key", "vessel_key"):
        v = row.get(col)
        if v in (None, ""):
            continue
        text = str(v).strip()
        if text.endswith(".0"):
            text = text[:-2]
        values[name].add(f"{col}:{text}")

multi = {n: sorted(v) for n, v in values.items() if len(v) > 1}
print("names with >1 raw identifier value:", len(multi), "total values:", sum(len(v) for v in multi.values()))
for n in sorted(multi):
    print(f"- {n}: {len(multi[n])} -> {multi[n]} (rows with this name: {rows_per_name[n]})")

inv = INV.build_inventory(session, [4], LocalStorage(s.storage_root))
engine = {n: sorted(v) for n, v in inv.name_index.items() if len(v) > 1}
print("\nengine ambiguous names:", len(engine), "candidates:", sum(len(v) for v in engine.values()))
for n in sorted(engine):
    print(f"- {n}: {len(engine[n])} -> {engine[n]}")
print("\nonly in the naive count:", sorted(set(multi) - set(engine)))
print("only in the engine count:", sorted(set(engine) - set(multi)))
