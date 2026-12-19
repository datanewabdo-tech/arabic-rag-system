"""Phase 3.1.2B - bounded all-vessel proximity discovery."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.ssb.query import _all_vessel_proximity, _all_vessel_proximity_answer, _proximity_params
from app.ssb.structured import Fix

T0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
META = {"file_name": "fixes.csv", "version_id": "v1", "document_id": "d1", "sheet": "input"}


def _fix(minutes: float, *, key: str = "mmsi:111111111", mmsi: str = "111111111", lat: float = 31.9, lon: float = 34.4) -> Fix:
    return Fix(key, mmsi, T0 + timedelta(minutes=minutes), lat, lon, sog=10.0)


def _run(fixes, *, start=None, end=None, focus_key=None, **kw):
    params = {"delta_minutes": 30, "radius_km": 2, "max_results": 10, "max_candidates": 1000}
    params.update(kw)
    return _all_vessel_proximity(
        fixes,
        [],
        start or T0,
        end or T0 + timedelta(hours=2),
        focus_key=focus_key,
        **params,
    )


def test_pair_within_time_and_distance() -> None:
    out = _run([_fix(0), _fix(10, key="mmsi:222222222", mmsi="222222222", lat=31.91)])
    assert out["pairs"] == 1
    pair = out["shown"][0]
    assert pair["a"] == "mmsi:111111111" and pair["b"] == "mmsi:222222222"
    assert pair["minutes"] == 10 and pair["km"] < 2


def test_no_matching_pairs() -> None:
    out = _run([_fix(0), _fix(10, key="mmsi:222222222", mmsi="222222222", lat=33.0)])
    assert out["pairs"] == 0


def test_exactly_simultaneous_observations() -> None:
    out = _run([_fix(0), _fix(0, key="mmsi:222222222", mmsi="222222222", lat=31.9)])
    assert out["shown"][0]["minutes"] == 0


def test_near_maximum_time_difference() -> None:
    out = _run(
        [
            _fix(0),
            _fix(29.9, key="mmsi:222222222", mmsi="222222222"),
            _fix(30.1, key="mmsi:333333333", mmsi="333333333"),
        ]
    )
    pairs = {(p["a"], p["b"]) for p in out["shown"]}
    assert ("mmsi:111111111", "mmsi:222222222") in pairs
    assert ("mmsi:111111111", "mmsi:333333333") not in pairs


def test_outside_the_requested_time_window() -> None:
    out = _run(
        [_fix(0), _fix(5, key="mmsi:222222222", mmsi="222222222")],
        start=T0 + timedelta(minutes=10),
        end=T0 + timedelta(hours=1),
    )
    assert out["pool"] == 0 and out["pairs"] == 0


def test_positions_outside_the_distance_threshold() -> None:
    out = _run([_fix(0), _fix(1, key="mmsi:222222222", mmsi="222222222", lat=31.95)], radius_km=1)
    assert out["pairs"] == 0


def test_invalid_coordinates_are_skipped() -> None:
    out = _run([_fix(0), _fix(1, key="mmsi:222222222", mmsi="222222222", lat=100.0)])
    assert out["pool"] == 1 and out["pairs"] == 0


def test_missing_timestamps_are_skipped() -> None:
    broken = Fix("mmsi:333333333", "333333333", None, 31.9, 34.4)  # type: ignore[arg-type]
    out = _run([_fix(0), broken, _fix(1, key="mmsi:222222222", mmsi="222222222")])
    assert out["pool"] == 2


def test_duplicate_pairs_are_suppressed_keeping_the_best() -> None:
    out = _run(
        [
            _fix(0),
            _fix(5, key="mmsi:222222222", mmsi="222222222", lat=31.95),
            _fix(6, key="mmsi:222222222", mmsi="222222222", lat=31.9001),
            _fix(1),
        ]
    )
    assert out["pairs"] == 1
    assert out["shown"][0]["km"] < 0.1  # the closest pair, not the first


def test_focus_vessel_restricts_pairs() -> None:
    out = _run(
        [
            _fix(0, key="mmsi:111111111", mmsi="111111111"),
            _fix(1, key="mmsi:222222222", mmsi="222222222"),
            _fix(2, key="mmsi:333333333", mmsi="333333333"),
        ],
        focus_key="mmsi:333333333",
    )
    assert all("mmsi:333333333" in (p["a"], p["b"]) for p in out["shown"])


def test_max_results_and_candidate_cap() -> None:
    fixes = [_fix(i) for i in range(6)] + [_fix(i, key=f"mmsi:2{i:08d}", mmsi=f"2{i:08d}") for i in range(6)]
    out = _run(fixes, max_results=3)
    assert len(out["shown"]) == 3
    capped = _run(fixes, max_candidates=2)
    assert capped["truncated"] is True


def test_invalid_mmsi_does_not_break_discovery() -> None:
    out = _run([_fix(0), _fix(1, key="bad-key", mmsi="12345")])
    assert out["pairs"] == 1
    assert out["shown"][0]["b_mmsi"] == "12345"


def test_params_are_bounded_and_clamped() -> None:
    p = _proximity_params("which vessels were within 5 km of each other in the last 1000 hours?")
    assert p["radius_km"] == 5 and p["explicit_radius"]
    assert p["window_hours"] == p["max_window_hours"] and p["clamped"]
    p2 = _proximity_params("which vessels were near each other?")
    assert p2["radius_km"] == 2 and p2["window_hours"] == 24 and not p2["clamped"]


def test_answer_is_labelled_as_possible_association_english_and_arabic() -> None:
    fixes = [_fix(0), _fix(5, key="mmsi:222222222", mmsi="222222222")]
    en = _all_vessel_proximity_answer("near each other", "en", fixes, [], META)
    assert "POSSIBLE ASSOCIATION" in en.text
    assert "not proof" in en.text and "not necessarily simultaneous" in en.text
    assert "Search: fixes.csv" in en.text
    assert en.answer_state == "relationship_unestablished"
    ar = _all_vessel_proximity_answer("بالقرب من بعضها", "ar", fixes, [], META)
    assert "ارتباط محتمل" in ar.text
    assert "ليس دليلًا" in ar.text


def test_matches_brute_force_on_random_small_pools() -> None:
    """The bounded search must equal an exhaustive search for the closest pair.

    Regression for the Phase 3.1.2 review: the previous two-pointer window
    skipped pairs and reported a farther, later observation.
    """
    import random

    from app.ssb.structured import haversine_km

    rng = random.Random(7)
    for _ in range(40):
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
            fixes,
            [],
            T0,
            end,
            delta_minutes=30,
            radius_km=50,
            max_results=10,
            max_candidates=1_000_000,
        )
        best_engine = {tuple(sorted((p["a"], p["b"]))): p["km"] for p in out["shown"]}
        best_brute: dict[tuple[str, str], float] = {}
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
        assert set(best_engine) == set(best_brute)
        for key, km in best_brute.items():
            assert abs(best_engine[key] - km) < 0.01, (key, best_engine[key], km)


def test_no_fixes_and_no_pairs_are_stated() -> None:
    empty = _all_vessel_proximity_answer("near each other", "en", [], [], META)
    assert "No AIS fixes" in empty.text
    far = _all_vessel_proximity_answer("near each other", "en", [_fix(0), _fix(1, key="mmsi:222222222", mmsi="222222222", lat=35.0)], [], META)
    assert "No vessel pairs" in far.text
