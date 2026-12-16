"""Deterministic SSB vessel/AIS functions on synthetic fix sets (no database)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.ssb.structured import (
    Fix,
    Vessel,
    activity_by_day,
    count_fixes,
    detect_gaps,
    distance_summary,
    first_position,
    haversine_km,
    in_range,
    last_position,
    nearest_position,
    parse_fixes,
    resolve_vessel,
    revisited_locations,
    speed_summary,
    time_span,
    vessel_proximity,
    visited_locations,
)

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _fix(minutes: int, lat: float, lon: float, sog: float | None = 10.0) -> Fix:
    return Fix("mmsi:1", "1", T0 + timedelta(minutes=minutes), lat, lon, sog=sog)


def test_parse_fixes_orders_and_skips_invalid() -> None:
    rows = [
        {"vessel_key": "k", "mmsi": "1", "at": "2026-12-01T01:00:00Z", "lat": "2", "lon": "3"},
        {"vessel_key": "k", "mmsi": "1", "at": "2026-12-01T00:00:00Z", "lat": 1, "lon": 1},
        {"vessel_key": "k", "mmsi": "1", "at": "bad", "lat": 1, "lon": 1},
        {"vessel_key": "k", "mmsi": "1", "at": "2026-12-01T02:00:00Z", "lat": None, "lon": 1},
    ]
    fixes = parse_fixes(rows)
    assert [f.lat for f in fixes] == [1.0, 2.0]


def test_range_first_last_nearest_count() -> None:
    fixes = [_fix(i * 60, 10 + i * 0.1, 20) for i in range(5)]
    assert first_position(fixes).lat == 10
    assert last_position(fixes).lat == 10.4
    later = in_range(fixes, start=T0 + timedelta(hours=2))
    assert count_fixes(later) == 3
    when = T0 + timedelta(hours=2, minutes=40)
    assert nearest_position(fixes, when).lat == 10.3  # 20 min away, not 40
    # never an interpolated position
    assert nearest_position(fixes, when).at.minute == 0


def test_haversine_distance_along_track_vs_straight() -> None:
    # one degree of latitude is ~111.2 km
    assert abs(haversine_km(0, 0, 1, 0) - 111.2) < 0.3
    line = [_fix(0, 10, 20), _fix(30, 10.1, 20), _fix(60, 10.2, 20)]
    out = distance_summary(line)
    assert out["fixes_used"] == 3
    assert abs(out["track_km"] - out["straight_km"]) < 0.05
    assert "haversine" in out["method"]
    one = distance_summary([_fix(0, 10, 20)])
    assert one["sparse"] and one["track_km"] == 0


def test_speed_uses_recorded_sog_only() -> None:
    fixes = [_fix(0, 1, 1, sog=10.0), _fix(10, 1, 1, sog=12.0), _fix(20, 1, 1, sog=None)]
    out = speed_summary(fixes)
    assert out["observations"] == 2
    assert out["min_kn"] == 10.0 and out["max_kn"] == 12.0
    assert speed_summary([_fix(0, 1, 1, sog=None)])["observations"] == 0


def test_gaps_report_both_ends_and_duration() -> None:
    fixes = [_fix(0, 10, 20), _fix(10, 10, 20), _fix(24 * 60 + 10, 10.5, 20.2)]
    gaps = detect_gaps(fixes, threshold_minutes=120)
    assert len(gaps) == 1
    g = gaps[0]
    assert g["minutes"] == 1440.0
    assert g["before"].at.minute == 10 and g["after"].at.hour == 0
    assert detect_gaps(fixes, threshold_minutes=10000) == []


def test_time_span_counts_unobserved_hours() -> None:
    fixes = [_fix(0, 1, 1), _fix(30, 1, 1), _fix(180, 1, 1)]
    span = time_span(fixes)
    assert span["covered_hours"] == 3.0
    assert span["gap_hours"] == 2.5  # only the >60 min interval


def test_visited_and_revisited_locations() -> None:
    # stays near (10,20), leaves to (11,21), comes back
    fixes = [
        _fix(0, 10.0, 20.0),
        _fix(10, 10.0005, 20.0),
        _fix(20, 11.0, 21.0),
        _fix(30, 10.0004, 20.0),
    ]
    visits = visited_locations(fixes, radius_km=1.0)
    assert len(visits) == 2
    again = revisited_locations(fixes, radius_km=1.0)
    assert len(again) == 1 and again[0]["visits"] == 2


def test_proximity_needs_both_time_and_space() -> None:
    a = [_fix(0, 10.0, 20.0), _fix(600, 10.0, 20.0)]
    b = [
        _fix(5, 10.001, 20.001),  # close in time and space
        _fix(700, 10.0, 20.0),  # same place, far in time
        _fix(600, 12.0, 22.0),  # same time, far away
    ]
    pairs = vessel_proximity(a, b, max_delta_minutes=30, radius_km=2)
    assert len(pairs) == 1
    assert pairs[0]["minutes"] == 5.0


def test_vessel_aggregates_and_ranking() -> None:
    from dataclasses import replace

    from app.ssb.structured import last_seen_by_vessel, rank_vessels, vessel_aggregates

    a = [_fix(i * 10, 10, 20) for i in range(3)]
    b = [replace(_fix(i * 10, 11, 21), vessel_key="mmsi:2", mmsi="2") for i in range(2)]
    agg = vessel_aggregates(a + b)
    assert agg["fixes"] == 5 and agg["vessels"] == 2 and agg["mmsi"] == 2
    assert agg["counts"] == {"mmsi:1": 3, "mmsi:2": 2}
    assert agg["per_vessel_min"] == 2 and agg["per_vessel_max"] == 3
    assert rank_vessels(agg["counts"], 2)[0] == ("mmsi:1", 3)
    assert rank_vessels(agg["counts"], 2, fewest=True)[0] == ("mmsi:2", 2)
    seen = last_seen_by_vessel(a + b)
    assert seen["mmsi:1"] > seen["mmsi:2"]


def test_count_events_by_kind() -> None:
    from app.ssb.structured import count_events

    rows = [{"kind": "ais_gap"}, {"kind": "ais_gap"}, {"kind": "risk_alert"}]
    assert count_events(rows, "ais_gap")["count"] == 2
    assert count_events(rows)["count"] == 3
    assert count_events(rows)["by_kind"]["ais_gap"] == 2
    assert count_events(rows, "unknown")["count"] == 0


def test_activity_by_day() -> None:
    fixes = [_fix(0, 1, 1), _fix(60, 1, 1), _fix(60 * 25, 1, 1)]
    assert activity_by_day(fixes) == {"2026-12-01": 2, "2026-12-02": 1}


def test_geographic_filters() -> None:
    from app.ssb.structured import count_by_grid_cell, in_bbox, nearest_fix_to_point, within_radius

    fixes = [_fix(0, 10.0, 20.0), _fix(10, 10.5, 20.5), _fix(20, 12.0, 22.0)]
    assert [f.lat for f in in_bbox(fixes, 9, 19, 11, 21)] == [10.0, 10.5]
    # ~78 km for 0.5 deg lat + 0.5 deg lon at 10 N; 2 deg lat is ~222 km
    near = within_radius(fixes, 10.0, 20.0, 100)
    assert [f.lat for f in near] == [10.0, 10.5]
    assert nearest_fix_to_point(fixes, 10.4, 20.4).lat == 10.5
    assert nearest_fix_to_point([], 1, 1) is None
    cells = count_by_grid_cell(fixes, 1.0)
    assert cells["10,20"] == 2 and cells["12,22"] == 1


def test_resolve_vessel_identifiers_before_names() -> None:
    vessels = [
        Vessel("mmsi:111111111", "111111111", "9000001", "ALPHA STAR"),
        Vessel("mmsi:222222222", "222222222", "9000002", "ALPHA DAWN"),
        Vessel("mmsi:333333333", "333333333", None, "BETA"),
    ]
    assert resolve_vessel(vessels, "111111111")[0].name == "ALPHA STAR"
    assert resolve_vessel(vessels, "9000002")[0].name == "ALPHA DAWN"
    assert resolve_vessel(vessels, "beta")[0].name == "BETA"
    match, cands = resolve_vessel(vessels, "alpha")
    assert match is None and len(cands) == 2  # ambiguous: ask, never guess
    assert resolve_vessel(vessels, "gamma") == (None, [])
