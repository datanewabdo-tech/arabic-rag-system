"""SSB question parsing and deterministic answer formatting (no database)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.core.corpus import corpus_of
from app.ssb.query import _find_vessel, _history_answer, _intent, _period
from app.ssb.structured import Fix, Vessel

NOV = datetime(2026, 11, 1, tzinfo=UTC)
DEC = datetime(2026, 12, 1, tzinfo=UTC)
VESSELS = [
    Vessel("mmsi:111111111", "111111111", "9000001", "ALPHA STAR"),
    Vessel("mmsi:222222222", "222222222", "9000002", "ALPHA DAWN"),
    Vessel("mmsi:333333333", "333333333", None, "BETA"),
]


def _fix(at: datetime, lat: float = 10.0, lon: float = 20.0, sog: float | None = 10.0) -> Fix:
    return Fix("mmsi:111111111", "111111111", at, lat, lon, sog=sog)


def test_intent_detection() -> None:
    assert _intent("Show me the movement history of vessel ALPHA STAR during November") == "movement"
    assert _intent("How many AIS fixes does ALPHA STAR have?") == "count"
    assert _intent("Were there gaps in the AIS observations?") == "gaps"
    assert _intent("ما المسافة التي قطعتها السفينة؟") == "distance"
    assert _intent("What is the capital of Japan?") is None


def test_period_resolves_the_only_year_of_the_month() -> None:
    fixes = [_fix(NOV), _fix(DEC)]
    start, end, label, problem = _period("movement history during November", fixes)
    assert (start, end, label, problem) == (NOV, DEC, "2026-11", None)


def test_period_never_invents_a_year() -> None:
    fixes = [_fix(NOV), _fix(NOV.replace(year=2025))]
    start, end, label, problem = _period("movement history during November", fixes)
    assert start is None and problem and "several years" in problem
    # a month without fixes resolves to the only year in the data and stays empty
    start, end, label, problem = _period("movement history during November", [_fix(DEC)])
    assert problem is None and start == NOV and start.year == 2026


def test_period_explicit_dates_and_year() -> None:
    start, end, _, problem = _period("from 2026-11-10 to 2026-11-20", [_fix(NOV)])
    assert problem is None and start.day == 10 and end.day == 21
    start, end, label, problem = _period("during November 2026", [_fix(NOV), _fix(DEC)])
    assert (start, end, label, problem) == (NOV, DEC, "2026-11", None)


def test_event_kind_wording_is_matched_to_stored_kind() -> None:
    from app.ssb.query import _match_event_kind

    rows = [{"kind": "ais_gap"}, {"kind": "risk_alert"}, {"kind": "eta_changed"}]
    assert _match_event_kind("How many vessel events of type AIS gap are there?", rows) == "ais_gap"
    assert _match_event_kind("how many risk-alert events?", rows) == "risk_alert"
    assert _match_event_kind("how many vessel events?", rows) is None


def test_vessel_resolution_prefers_identifiers() -> None:
    assert _find_vessel("vessel 111111111", VESSELS)[0].name == "ALPHA STAR"
    assert _find_vessel("vessel IMO 9000002", VESSELS)[0].name == "ALPHA DAWN"
    assert _find_vessel("ALPHA STAR", VESSELS)[0].name == "ALPHA STAR"
    match, candidates = _find_vessel("compare ALPHA STAR with ALPHA DAWN", VESSELS)
    assert match is None and len(candidates) == 2  # ambiguous: ask, never guess


def test_history_answer_is_honest_about_sparse_data() -> None:
    fixes = [_fix(NOV.replace(day=10)), _fix(NOV.replace(day=12, hour=6))]
    text = _history_answer(VESSELS[0], fixes, NOV, DEC, "2026-11", "en")
    assert "AIS fixes: 2" in text
    assert "not a complete route" in text
    assert "Gaps over 6 h" in text
    assert "not evidence of intent" in text
    assert "no cause is attributed" in text
    # empty period: say so, never fabricate
    empty = _history_answer(VESSELS[0], [], NOV, DEC, "2026-11", "en")
    assert "No AIS fixes" in empty


def test_history_answer_arabic() -> None:
    text = _history_answer(VESSELS[0], [_fix(NOV)], NOV, DEC, "2026-11", "ar")
    assert "عدد نقاط AIS" in text
    assert "المسار متقطع" in text  # one fix is never a route
    assert "لم تُنسب أي فجوة إلى سبب" in text


def test_corpus_of_document_keys() -> None:
    assert corpus_of("ssb:obs:news:1") == "ssb"
    assert corpus_of("hr/policy_v1.docx") == "main"
    assert corpus_of("") == "main"
