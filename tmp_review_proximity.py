"""Independent re-check of the proximity results after the 3.1.2 review (read-only)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import structured as S
from app.ssb.query import _all_vessel_proximity, load_ssb_tables

s = Settings()
session = sessionmaker(bind=get_engine(s))()
fixes = S.parse_fixes(load_ssb_tables(session, [4], LocalStorage(s.storage_root))["fixes"]["rows"])
end = max(f.at for f in fixes) + timedelta(seconds=1)


def brute(start, end, delta_min, radius_km):
    pool = [
        f
        for f in fixes
        if start <= f.at < end and -90 <= f.lat <= 90 and -180 <= f.lon <= 180
    ]
    best = {}
    window_pairs = 0
    for i, a in enumerate(pool):
        for b in pool[i + 1 :]:
            if (b.at - a.at).total_seconds() > delta_min * 60:
                break
            if b.vessel_key == a.vessel_key:
                continue
            window_pairs += 1
            km = S.haversine_km(a.lat, a.lon, b.lat, b.lon)
            if km <= radius_km:
                key = tuple(sorted((a.vessel_key, b.vessel_key)))
                if key not in best or km < best[key][0]:
                    best[key] = (km, abs((b.at - a.at).total_seconds()) / 60)
    return len(pool), window_pairs, best


for hours, delta, radius, cap in (
    (24, 30, 2, 200_000),
    (72, 100, 50, 200_000),
    (72, 120, 500, 200_000),
    (72, 120, 500, 5_000_000),
):
    start = end - timedelta(hours=hours)
    out = _all_vessel_proximity(
        fixes, [], start, end, delta_minutes=delta, radius_km=radius, max_results=5, max_candidates=cap
    )
    n_pool, window_pairs, best = brute(start, end, delta, radius)
    top = sorted(best.items(), key=lambda kv: kv[1][0])[:3]
    print(
        f"hours={hours} delta={delta} radius={radius} cap={cap}: pool={n_pool} "
        f"time-window fix pairs={window_pairs} | engine candidates={out['candidates']} "
        f"truncated={out['truncated']} pairs={out['pairs']}"
    )
    print("  engine:", [(p["a"], p["b"], p["km"], p["minutes"]) for p in out["shown"][:3]])
    print("  brute closest:", [(k, round(v[0], 3), round(v[1], 1)) for k, v in top])
