"""WS1C/WS1D: plan validation, identity engine, executors and templates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.ssb import core
from app.ssb.planner import plan_deterministic


def _tables() -> dict:
    base = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    fixes = [
        {"vessel_key": "mmsi:636018325", "mmsi": 636018325, "at": base.isoformat(), "lat": 10.0, "lon": 10.0, "sog": 5.0},
        {"vessel_key": "mmsi:636018325", "mmsi": 636018325, "at": (base + timedelta(hours=10)).isoformat(), "lat": 10.1, "lon": 10.1, "sog": 7.0},
        {"vessel_key": "mmsi:636018325", "mmsi": 636018325, "at": (base + timedelta(hours=30)).isoformat(), "lat": 10.2, "lon": 10.2, "sog": 6.0},
        {"vessel_key": "mmsi:311000246", "mmsi": 311000246, "at": base.isoformat(), "lat": 10.0, "lon": 10.01, "sog": 4.0},
        {"vessel_key": "mmsi:311000246", "mmsi": 311000246, "at": (base + timedelta(hours=1)).isoformat(), "lat": 10.0, "lon": 10.02, "sog": 4.0},
    ]
    vessels = [
        {"key": "mmsi:636018325", "name": "MSC LEA II", "mmsi": 636018325, "imo": 9162643},
        {"key": "mmsi:311000246", "name": "SEAPEAK CREOLE", "mmsi": 311000246, "imo": 9247431},
    ]
    events = [
        {"id": "vessel_event:1", "vessel_key": "mmsi:636018325", "kind": "ais_gap", "severity": "critical", "occurred_at": base.isoformat()},
        {"id": "vessel_event:2", "vessel_key": "mmsi:636018325", "kind": "risk_alert", "severity": "warning", "occurred_at": base.isoformat()},
        {"id": "vessel_event:3", "vessel_key": "mmsi:311000246", "kind": "ais_gap", "severity": "warning", "occurred_at": base.isoformat()},
    ]
    return {
        "fixes": {"rows": fixes, "file_name": "fixes.csv", "version_id": "abcdef01-0000"},
        "vessels": {"rows": vessels},
        "events": {"rows": events},
    }


# ------------------------------------------------------------------------ plans
def test_plan_validation_accepts_a_valid_plan() -> None:
    plan = core.validate_plan({"steps": [{"op": "vessel_metrics", "params": {"vessel": "MSC LEA II"}}]})
    assert plan.ops() == ["vessel_metrics"]


@pytest.mark.parametrize(
    "raw",
    [
        {"steps": [{"op": "drop_table"}]},
        {"steps": [{"op": "vessel_metrics", "params": {"roles": [1]}}]},
        {"steps": [{"op": "vessel_metrics", "params": {"sql": "select 1"}}]},
        {"steps": [{"op": "vessel_metrics", "params": {}}], "permissions": []},
        {"steps": []},
        {"steps": [{"op": "vessel_metrics", "params": {}}] * 5},
        {"steps": [{"op": "vessel_metrics", "params": {}}], "status": "maybe"},
    ],
)
def test_plan_validation_rejects_bad_plans(raw: dict) -> None:
    with pytest.raises(core.PlanRejected):
        core.validate_plan(raw)


def test_plan_has_no_authorization_fields() -> None:
    plan = core.validate_plan({"steps": [{"op": "identity_lookup", "params": {"vessel": "X"}}]})
    assert "roles" not in plan.as_dict()["steps"][0]["params"]


# ----------------------------------------------------------------------- fast path
@pytest.mark.parametrize(
    ("question", "op"),
    [
        ("Which vessels experienced AIS gaps longer than 24 hours?", "gaps_threshold"),
        ("How many AIS fixes were recorded each day during December 2026?", "fixes_per_period"),
        ("List all vessels that transmitted AIS on 10 December 2026.", "vessels_by_day"),
        ("Which vessels have the highest number of recorded events?", "rank_vessels"),
        ("Are area sweep records available in the current dataset?", "availability"),
        ("How many records are available in each SSB data category?", "category_inventory"),
        ("Which vessels were closest to each other?", "proximity"),
        ("What was the longest AIS gap recorded for MSC LEA II?", "longest_gap"),
        ("What MMSI and IMO numbers are associated with MSC LEA II?", "identity_lookup"),
        ("هل توجد سفن مرتبطة بأكثر من رقم MMSI؟", "identity_conflicts"),
    ],
)
def test_fast_path_recognises_clear_forms(question: str, op: str) -> None:
    plan = plan_deterministic(question)
    assert plan is not None and plan.ops() == [op], (question, plan)


def test_fast_path_does_not_guess():
    assert plan_deterministic("Tell me something interesting about the sea.") is None


# ---------------------------------------------------------------------- identity
def test_identity_merges_only_on_valid_shared_identifiers() -> None:
    engine = core.IdentityEngine(
        [
            ("VESSEL A", "636018325", None),
            ("VESSEL A ALIAS", "636018325", "9162643"),
            ("VESSEL B", "311000246", "9162643"),  # same IMO -> same identity
            ("OTHER", None, None),
            ("BAD MERGE", "12345", None),  # invalid MMSI never merges
        ]
    )
    ident = engine.by_mmsi["636018325"]
    assert ident is engine.by_mmsi["311000246"]
    assert "9162643" in ident.imo
    assert engine.by_name["other"] != [ident]


def test_identity_conflicts_and_counts_are_separate_definitions() -> None:
    engine = core.IdentityEngine(
        [
            ("NAME X", "111111111", "9000001"),
            ("NAME X", "222222222", "9000002"),
        ]
    )
    conflicts = engine.conflicts()
    assert conflicts["name_with_multiple_mmsi"]["name x"] == ["111111111", "222222222"]
    counts = engine.counts({"111111111", "222222222", "333333333"}, tracked_records=2)
    assert counts["unique_valid_mmsi"] == 2
    assert counts["vessels_with_ais_fixes"] == 3
    assert counts["tracked_vessel_records"] == 2
    assert counts["identity_conflicts"] >= 1


# ---------------------------------------------------------------------- executors
def test_vessel_metrics_executor() -> None:
    data = core.load(_tables())
    plan = core.validate_plan(
        {"steps": [{"op": "vessel_metrics", "params": {"vessel": "MMSI 636018325"}}]}
    )
    result = core.execute(plan, data)
    assert any("3 AIS fixes" in f for f in result.facts), result.facts
    assert any("20.00 h" in f for f in result.facts), result.facts  # 10h then 20h gap


def test_gaps_threshold_uses_fixes_not_alert_text() -> None:
    data = core.load(_tables())
    plan = core.validate_plan({"steps": [{"op": "gaps_threshold", "params": {"hours": 6}}]})
    result = core.execute(plan, data)
    assert "1 vessels" in result.facts[0]  # only MSC LEA II has a >6h gap
    assert all(row[0] == "636018325" for row in result.rows)


def test_fixes_per_period_groups_by_day() -> None:
    data = core.load(_tables())
    plan = core.validate_plan({"steps": [{"op": "fixes_per_period", "params": {"month": "2026-12"}}]})
    result = core.execute(plan, data)
    assert dict((r[0], r[1]) for r in result.rows) == {"2026-12-01": 4, "2026-12-02": 1}


def test_vessels_by_day_and_ranking() -> None:
    data = core.load(_tables())
    day = core.execute(
        core.validate_plan({"steps": [{"op": "vessels_by_day", "params": {"date": "2026-12-01"}}]}),
        data,
    )
    assert "2 vessels" in day.facts[0]
    rank = core.execute(
        core.validate_plan({"steps": [{"op": "rank_vessels", "params": {"by": "fixes", "limit": 2}}]}),
        data,
    )
    assert rank.rows[0][0] == "mmsi:636018325" and rank.rows[0][1] == 3


def test_mmsi_without_imo() -> None:
    tables = _tables()
    tables["vessels"]["rows"] = [
        {"key": "mmsi:636018325", "name": "MSC LEA II", "mmsi": 636018325, "imo": 9162643}
    ]
    data = core.load(tables)
    result = core.execute(core.validate_plan({"steps": [{"op": "mmsi_without_imo"}]}), data)
    assert any("311000246" in str(r) for r in result.rows)


def test_proximity_across_the_antimeridian() -> None:
    at = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    tables = {
        "fixes": {
            "rows": [
                {"vessel_key": "a", "mmsi": 1, "at": at.isoformat(), "lat": 0.0, "lon": 179.995},
                {"vessel_key": "b", "mmsi": 2, "at": at.isoformat(), "lat": 0.0, "lon": -179.995},
            ]
        }
    }
    data = core.load(tables)
    result = core.execute(core.validate_plan({"steps": [{"op": "proximity"}]}), data)
    assert result.rows and result.rows[0][2] < 2.0


def test_availability_reports_not_ingested_not_zero() -> None:
    data = core.load(_tables())
    plan = core.validate_plan(
        {"steps": [{"op": "availability", "params": {"dataset": "vessels/area-sweeps.jsonl", "lang": "en"}}]}
    )
    result = core.execute(plan, data)
    text = " ".join(result.facts)
    assert "not ingested" in text.lower() and "75" in text


def test_record_lookup_returns_only_the_named_record() -> None:
    data = core.load(_tables())
    plan = core.validate_plan(
        {"steps": [{"op": "record_lookup", "params": {"record_type": "vessel_event", "record_id": "vessel_event:1"}}]}
    )
    result = core.execute(plan, data)
    assert "vessel_event:1" in result.facts[0]
    assert "vessel_event:2" not in result.facts[0]


# ------------------------------------------------------------------------- render
def test_activity_window_end_date_is_inclusive() -> None:
    data = core.load(_tables())
    plan = core.validate_plan(
        {
            "steps": [
                {
                    "op": "activity_in_window",
                    "params": {"start": "2026-12-01", "end": "2026-12-01"},
                }
            ]
        }
    )
    result = core.execute(plan, data)
    # 4 fixes on 1 December, including the 22:00 one, must be inside a one-day window.
    assert "4 AIS fixes" in result.facts[0], result.facts


def test_render_keeps_values_and_adds_interpretation() -> None:
    data = core.load(_tables())
    plan = core.validate_plan(
        {"steps": [{"op": "vessel_metrics", "params": {"vessel": "MMSI 636018325"}}]}
    )
    result = core.execute(plan, data)
    for lang in ("en", "ar"):
        text = core.render(plan, result, lang)
        assert "636018325" in text and "3" in text
        assert ("Interpreted as" in text) if lang == "en" else ("فُسّر" in text)


def test_render_never_drops_values_when_rows_are_long() -> None:
    data = core.load(_tables())
    plan = core.validate_plan({"steps": [{"op": "gaps_threshold", "params": {"hours": 1}}]})
    result = core.execute(plan, data)
    text = core.render(plan, result, "en")
    assert "636018325" in text and "20" in text and "2" in text
