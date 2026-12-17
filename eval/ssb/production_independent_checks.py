"""Independent checks for the 100-question production set.

Reads the stored SSB table files directly (DuckDB files under
``data/storage/derived/<version>/tables.duckdb``, located through the document
registry) and computes expected values with plain SQL and a local haversine -
not with the application's query helpers. Read-only.
"""

from __future__ import annotations

import json
import math

import duckdb
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import get_engine

EARTH_KM = 6371.0088


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def _duckdb_path(storage_root: str, version_id: str) -> str:
    return f"{storage_root}/derived/{version_id}/tables.duckdb"


def _rows(path: str) -> tuple[list[str], list[dict[str, object]]]:
    con = duckdb.connect(":memory:")
    try:
        con.execute(f"ATTACH '{path}' AS v (READ_ONLY)")
        table = con.execute("SHOW TABLES FROM v").fetchone()[0]
        cur = con.execute(f'SELECT * FROM v."{table}"')
        cols = [d[0] for d in cur.description or []]
        data = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    finally:
        con.close()
    return cols, data


def main() -> int:
    settings = Settings()
    engine = get_engine(settings)
    storage_root = settings.storage_root.as_posix()
    out: dict[str, object] = {}
    with engine.connect() as conn:
        for key in ("ssb:table:fixes", "ssb:table:tracked-vessels"):
            row = conn.execute(
                text(
                    "SELECT dv.id FROM documents d JOIN document_versions dv "
                    "ON dv.document_id = d.id AND dv.is_latest "
                    "WHERE d.document_key = :key AND d.deleted_at IS NULL"
                ),
                {"key": key},
            ).fetchone()
            if row is None:
                out[key] = "not found"
                continue
            path = _duckdb_path(storage_root, str(row[0]))
            cols, data = _rows(path)
            out[key] = {"rows": len(data), "columns": cols}
            if key == "ssb:table:fixes":
                fixes = data
                out["fixes"] = {
                    "rows": len(fixes),
                    "distinct_mmsi": len({r["mmsi"] for r in fixes if r.get("mmsi")}),
                    "distinct_vessel_key": len(
                        {r["vessel_key"] for r in fixes if r.get("vessel_key")}
                    ),
                    "within_100km_27_5_33_0": sum(
                        1
                        for r in fixes
                        if haversine(27.5, 33.0, float(r["lat"]), float(r["lon"])) <= 100
                    ),
                    "within_50km_30_32": sum(
                        1
                        for r in fixes
                        if haversine(30.0, 32.0, float(r["lat"]), float(r["lon"])) <= 50
                    ),
                    "within_5km_31_9_34_4": sum(
                        1
                        for r in fixes
                        if haversine(31.9, 34.4, float(r["lat"]), float(r["lon"])) <= 5
                    ),
                    "box_lat9_11_lon19_21": sum(
                        1
                        for r in fixes
                        if 9 <= float(r["lat"]) <= 11 and 19 <= float(r["lon"]) <= 21
                    ),
                    "box_lat30_32_lon31_33": sum(
                        1
                        for r in fixes
                        if 30 <= float(r["lat"]) <= 32 and 31 <= float(r["lon"]) <= 33
                    ),
                }
                per: dict[str, int] = {}
                for r in fixes:
                    per[str(r["vessel_key"])] = per.get(str(r["vessel_key"]), 0) + 1
                out["fixes_per_vessel"] = {
                    "min": min(per.values()),
                    "max": max(per.values()),
                    "median": sorted(per.values())[len(per) // 2],
                    "vessels": len(per),
                }
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
