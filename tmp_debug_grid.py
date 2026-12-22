import math
import random
from datetime import UTC, datetime, timedelta

from app.ssb.query import _all_vessel_proximity
from app.ssb.structured import Fix, haversine_km

T0 = datetime(2026, 12, 1, tzinfo=UTC)
rng = random.Random(7)
for case in range(40):
    n = rng.randint(4, 14)
    keys = ["mmsi:111111111", "mmsi:222222222", "mmsi:333333333"]
    fixes = [
        Fix(
            rng.choice(keys),
            rng.choice(keys).split(":")[1],
            T0 + timedelta(minutes=rng.randint(0, 120)),
            rng.uniform(31.0, 32.0),
            rng.uniform(34.0, 35.0),
        )
        for _ in range(n)
    ]
    end = max(f.at for f in fixes) + timedelta(minutes=1)
    out = _all_vessel_proximity(
        fixes, [], T0, end, delta_minutes=30, radius_km=50, max_results=10, max_candidates=1_000_000
    )
    best_engine = {(p["a"], p["b"]): p["km"] for p in out["shown"]}
    best_brute = {}
    for i, a in enumerate(fixes):
        for b in fixes[i + 1 :]:
            if a.vessel_key == b.vessel_key:
                continue
            if abs((b.at - a.at).total_seconds()) > 30 * 60:
                continue
            km = haversine_km(a.lat, a.lon, b.lat, b.lon)
            if km > 50:
                continue
            key = tuple(sorted((a.vessel_key, b.vessel_key)))
            best_brute[key] = min(best_brute.get(key, 1e9), km)
    if set(best_engine) != set(best_brute) or any(
        abs(best_engine[k] - v) > 0.01 for k, v in best_brute.items() if k in best_engine
    ):
        print("case", case, "n", n, "engine", best_engine, "brute", best_brute)
        for f in sorted(fixes, key=lambda f: (f.at, f.vessel_key)):
            print("  ", f.vessel_key, f.at, f.lat, f.lon)
        break
