"""Phase 3.1 deterministic routing, identity and validation guards."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.generation.pipeline import _missing_referent, _sql_family_ok
from app.ssb.query import (
    _CATEGORY_Q,
    _DOC_INVENTORY_Q,
    _EVENTS_NEAR_Q,
    _EVENT_KIND_COUNTS_Q,
    _GAP_CAUSE_Q,
    _LIVE_TIME_Q,
    _REGISTRY_TOTAL_Q,
    _VISIT_Q,
    _coverage_answer,
    _coverage_ranges,
    _documentation_inventory,
    _event_kind_counts,
    _events_near,
    _find_vessel,
    _gap_cause_answer,
    _invalid_identifier,
    _registry_total,
    _requested_date_outside,
    _visits_answer,
)
from app.ssb.structured import Fix, Vessel

DT = datetime(2026, 12, 1, tzinfo=UTC)
META = {
    "file_name": "fixes.csv",
    "version_id": "v1",
    "document_id": "d1",
    "sheet": "input",
}
VESSELS = [Vessel("mmsi:636018325", "636018325", "9162643", "MSC LEA II")]


def _fix(hours: int, lat: float = 31.9, lon: float = 34.4) -> Fix:
    return Fix("mmsi:636018325", "636018325", DT + timedelta(hours=hours), lat, lon, sog=10.0)


class _Rows:
    def __init__(self, rows: list[tuple]) -> None:
        self.rows = rows

    def all(self) -> list[tuple]:
        return self.rows


class _Session:
    def __init__(self, rows: list[tuple] | None = None, scalar: int = 0) -> None:
        self.rows = rows or []
        self._scalar = scalar

    def execute(self, _stmt: object) -> _Rows:
        return _Rows(self.rows)

    def scalar(self, _stmt: object) -> int:
        return self._scalar


# ------------------------------------------------------------------ EN/AR routing
@pytest.mark.parametrize(
    ("pattern", "question"),
    [
        (_DOC_INVENTORY_Q, "Which documentation files are included in the SSB sample?"),
        (_DOC_INVENTORY_Q, "ما هي الوثائق المتاحة في عينة SSB؟"),
        (_REGISTRY_TOTAL_Q, "How many SSB records were ingested in total?"),
        (_REGISTRY_TOTAL_Q, "كم عدد سجلات SSB التي تم إدخالها إجمالًا؟"),
        (_EVENT_KIND_COUNTS_Q, "How many events of each type occurred?"),
        (_EVENT_KIND_COUNTS_Q, "عدد الأحداث حسب النوع"),
        (_EVENTS_NEAR_Q, "Which events occurred near these coordinates?"),
        (_EVENTS_NEAR_Q, "أحداث بالقرب من هذا الموقع"),
        (_LIVE_TIME_Q, "Which vessels passed through the Suez Canal yesterday?"),
        (_LIVE_TIME_Q, "أين السفينة الآن؟"),
        (_GAP_CAUSE_Q, "What caused the AIS gap of MSC LEA II?"),
        (_GAP_CAUSE_Q, "ما سبب الفجوة في بيانات AIS؟"),
        (_VISIT_Q, "Which ports did MSC LEA II visit?"),
        (_VISIT_Q, "المواقع التي زارتها السفينة"),
        (_CATEGORY_Q, "Which categories have the highest number of observations?"),
        (_CATEGORY_Q, "ما الفئات التي لديها أكبر عدد من الملاحظات؟"),
    ],
)
def test_phase31_patterns_match_english_and_arabic(pattern, question: str) -> None:
    assert pattern.search(question), question


@pytest.mark.parametrize(
    "question",
    [
        "How many vessels are tracked?",
        "What is the distribution of AIS observations per vessel?",
        "Show me the movement history of vessel MSC LEA II during December 2026.",
        "Which vessels were recorded within 5 km of 31.9, 34.4?",
        "How many AIS fixes are recorded for SEAPEAK CREOLE?",
    ],
)
def test_phase31_patterns_do_not_steal_existing_questions(question: str) -> None:
    for pattern in (
        _DOC_INVENTORY_Q,
        _REGISTRY_TOTAL_Q,
        _EVENT_KIND_COUNTS_Q,
        _LIVE_TIME_Q,
        _GAP_CAUSE_Q,
        _VISIT_Q,
        _CATEGORY_Q,
    ):
        assert not pattern.search(question), (pattern.pattern, question)


# --------------------------------------------------------------------- registry
def test_documentation_inventory_distinguishes_registry_from_qdrant() -> None:
    rows = [
        ("README.md", "ssb:doc:README.md", "needs_review", 12, "v-readme"),
        ("README.md", "ssb:doc:reports/README.md", "ready", 4, "v-reports"),
        ("schema.sql", "ssb:doc:schema.sql", "ready", 8, "v-schema"),
    ]
    # Without Qdrant verification: eligibility is not presented as searchability.
    r = _documentation_inventory(_Session(rows), [4], "en")
    assert r is not None
    assert "essb:doc" not in r.text  # human label, not the raw key
    assert "README.md: REGISTERED, INGESTED, HAS CHUNKS 12" in r.text
    assert "NOT SEARCHABLE (registry" in r.text
    assert "SEARCHABILITY NOT VERIFIED" in r.text
    assert "Source: document registry" in r.text and "NOT independently verified" in r.text
    assert r.source_file == "document registry"

    # With Qdrant verification: points and review_ok blocking are reported.
    def verify(version_id: str) -> tuple[int, int]:
        return {"v-readme": (12, 12), "v-reports": (4, 0), "v-schema": (8, 2)}[version_id]

    v = _documentation_inventory(_Session(rows), [4], "en", verify)
    assert v is not None
    assert "VERIFIED SEARCHABLE (4 points)" in v.text
    assert "PARTIALLY SEARCHABLE (2 of 8 points blocked)" in v.text
    assert "Qdrant review_ok verified" in v.text

    def all_blocked(version_id: str) -> tuple[int, int]:
        return (4, 4)

    b = _documentation_inventory(_Session(rows), [4], "en", all_blocked)
    assert b is not None and "NOT SEARCHABLE (4 of 4 points blocked by review_ok)" in b.text


def test_documentation_inventory_none_without_documents() -> None:
    assert _documentation_inventory(_Session([]), [4], "en") is None


def test_registry_total_is_a_document_count_not_records() -> None:
    r = _registry_total(_Session(scalar=1023), [4], "en")
    assert r is not None
    assert "1023" in r.text and "document count" in r.text
    assert "source-record" in r.text


# ------------------------------------------------------------------------ events
def test_event_kind_counts_from_the_events_table() -> None:
    rows = [{"kind": "ais_gap"}, {"kind": "ais_gap"}, {"kind": "risk_alert"}]
    r = _event_kind_counts(rows, "en", META)
    assert "- ais_gap: 2" in r.text and "- risk_alert: 1" in r.text
    assert "not the upstream system" in r.text


def test_events_near_uses_coordinates_and_radius() -> None:
    events = [
        {"id": "e1", "kind": "risk_alert", "lat": 31.95, "lon": 34.4, "occurred_at": "2026-12-01T00:00:00Z"},
        {"id": "e2", "kind": "risk_alert", "lat": 35.0, "lon": 34.4, "occurred_at": "2026-12-01T00:00:00Z"},
        {"id": "e3", "kind": "ais_gap", "lat": None, "lon": None},
    ]
    r = _events_near("events within 50 km of 31.9, 34.4", "en", events, [], VESSELS, META)
    assert "Events within 50 km of 31.9, 34.4: 1." in r.text
    assert "e1" in r.text and "e2" not in r.text and "e3" not in r.text


def test_events_near_asks_for_a_reference_without_coordinates_or_vessel() -> None:
    r = _events_near("Which events occurred near these coordinates?", "en", [], [], VESSELS, META)
    assert "Give a geographic reference" in r.text


def test_events_near_uses_the_vessel_last_position() -> None:
    r = _events_near(
        "Which events occurred near MSC LEA II's position?",
        "en",
        [{"id": "e1", "kind": "risk_alert", "lat": 31.9, "lon": 34.4}],
        [_fix(1), _fix(2)],
        VESSELS,
        META,
    )
    assert "reference: last recorded position of MSC LEA II" in r.text
    assert "Events within 50 km" in r.text and ": 1." in r.text


# ------------------------------------------------------------------ temporal/gaps
def test_coverage_answer_states_historical_coverage() -> None:
    lines = [
        "fixes coverage (2 records):",
        "- at (source position time): 2026-12-01 00:00 UTC to 2026-12-01 05:00 UTC [2 values, UTC]",
    ]
    r = _coverage_answer("...", "en", "fixes", lines, META, True)
    assert "historical AIS data, not a live feed" in r.text
    assert "2026-12-01 00:00 UTC" in r.text
    assert r.answer_state == "out_of_coverage"
    # A non-AIS dataset is named explicitly instead of being described as AIS.
    r2 = _coverage_answer("...", "en", "vessel-events", ["vessel-events coverage:"], META, True)
    assert "historical data, not a live feed (vessel-events)" in r2.text


def test_coverage_ranges_keep_fields_separate_and_handle_nulls() -> None:
    rows = [
        {"occurred_at": "2026-12-01T00:00:00Z", "sent_at": "2026-12-01T01:00:00Z"},
        {"occurred_at": "2026-12-03T00:00:00Z", "sent_at": None},
        {"occurred_at": None, "sent_at": ""},
    ]
    ranges = _coverage_ranges(rows, (("occurred_at", "event"), ("sent_at", "delivery")))
    assert ranges["occurred_at"]["count"] == 2
    assert str(ranges["occurred_at"]["min"]).startswith("2026-12-01")
    assert str(ranges["occurred_at"]["max"]).startswith("2026-12-03")
    assert ranges["sent_at"]["count"] == 1
    assert ranges["sent_at"]["min"] == ranges["sent_at"]["max"]


def test_requested_date_outside_uses_the_primary_range() -> None:
    rows = [{"at": "2026-11-10T00:00:00Z"}, {"at": "2026-12-15T00:00:00Z"}]
    ranges = _coverage_ranges(rows, (("at", "position"),))
    assert _requested_date_outside("positions on 2026-01-01", ranges)
    assert not _requested_date_outside("positions on 2026-12-01", ranges)
    assert not _requested_date_outside("positions on 2026-12-15", ranges)
    assert not _requested_date_outside("no date here", ranges)
    assert not _requested_date_outside("positions on 2026-01-01", {})


def test_gap_cause_answer_is_direct_and_honest() -> None:
    r = _gap_cause_answer(VESSELS[0], [_fix(0), _fix(10)], "en", META)
    assert r.text.startswith("Cause: not recorded in the available AIS data.")
    assert "Gaps over 6 h: 1" in r.text
    assert "not evidence of intent" in r.text
    assert "First observed" not in r.text  # not the full history


def test_visits_separate_destinations_from_inferred_stay_areas() -> None:
    events = [{"vessel_key": "mmsi:636018325", "kind": "dest_changed", "occurred_at": "2026-12-02T00:00:00Z", "meta": '{"destination": "ITGIT"}'}]
    r = _visits_answer(VESSELS[0], [_fix(0), _fix(0, 31.9, 34.4), _fix(1, 32.0, 34.5)], events, "en", META)
    assert "Recorded destination changes (events): 1" in r.text
    assert "ITGIT" in r.text
    assert "inferred visits, not confirmed port calls" in r.text
    assert "No port names are assigned" in r.text
    assert "Position observations: 3 AIS fixes." in r.text


# ---------------------------------------------------------------- identifiers
@pytest.mark.parametrize(
    ("question", "kind"),
    [
        ("What vessel has MMSI 12345?", "MMSI"),
        ("What vessel has IMO 1234570?", "IMO"),
        ("ما هي السفينة ذات MMSI ١٢٣٤٥؟", "MMSI"),
    ],
)
def test_invalid_identifiers_are_rejected(question: str, kind: str) -> None:
    bad = _invalid_identifier(question)
    assert bad is not None and bad[0] == kind


@pytest.mark.parametrize(
    "question",
    [
        "What vessel has MMSI 636018325?",
        "What vessel has IMO 9162643?",
        "What vessel has MMSI ٦٣٦٠١٨٣٢٥?",
    ],
)
def test_valid_identifiers_are_not_rejected(question: str) -> None:
    assert _invalid_identifier(question) is None


def test_arabic_indic_identifiers_resolve() -> None:
    assert _find_vessel("MMSI ١١١١١١١١١", [
        Vessel("mmsi:111111111", "111111111", None, "ALPHA")
    ])[0].name == "ALPHA"


# ------------------------------------------------------------- referent guard
@pytest.mark.parametrize(
    "question",
    [
        "Which MMSI belongs to the vessel named in this news item?",
        "What is the IMO of that vessel in the document?",
        "Which vessel does this record refer to?",
        "ما هو IMO السفينة المذكورة في هذا التقرير؟",
        "Where was this vessel observed?",
    ],
)
def test_missing_referents_are_detected(question: str) -> None:
    assert _missing_referent(question, None)


@pytest.mark.parametrize(
    "question",
    [
        "Which MMSI belongs to MSC LEA II?",
        "Which MMSI belongs to the vessel with MMSI 636018325?",
        "What does the SSB screening guide say?",
        "How many AIS fixes are recorded for SEAPEAK CREOLE?",
    ],
)
def test_real_referents_are_not_blocked(question: str) -> None:
    assert not _missing_referent(question, None)


def test_history_resolves_a_follow_up() -> None:
    assert not _missing_referent(
        "Show its history.", [("user", "Find the vessel with MMSI 636018325.")]
    )
    # An identity follow-up needs an exact identifier supplied by the user.
    assert not _missing_referent(
        "What is the IMO of that vessel in the document?",
        [("user", "Look at the vessel with IMO 9162643.")],
    )
    # An assistant clarification is LLM text, never identity evidence.
    assert _missing_referent(
        "What is the IMO of that vessel in the document?",
        [("user", "Open the vessel report."), ("assistant", "Which vessel?")],
    )
    # A name-only mention in the user's message is not an exact identifier.
    assert _missing_referent(
        "What is the MMSI of this vessel?", [("user", "Read the report about AURORA.")]
    )
    # A vessel follow-up after a name-only turn is clarified again.
    assert _missing_referent(
        "Show its history.", [("user", "Find the vessel called AURORA.")]
    )
    assert not _missing_referent(
        "Show its history.", [("user", "Find the vessel with MMSI 636018325.")]
    )
    # Document follow-ups keep working from history.
    assert not _missing_referent(
        "Summarize this report.", [("user", "Open the maritime report.")]
    )
    # "its MMSI" is an identity claim.
    assert _missing_referent(
        "What is its MMSI?", [("user", "The report mentions the vessel AURORA.")]
    )


# ------------------------------------------------------------------ SQL guard
def test_sql_family_guard_rejects_unrelated_tables() -> None:
    assert not _sql_family_ok(
        "How many news records are in the original SSB system?",
        "main/upload/abc",
        "TARANIS_DOCUMENTATION_EN.md",
    )
    assert _sql_family_ok(
        "How many news records are in the original SSB system?",
        "ssb:obs:news:1",
        "obs_news_1.md",
    )
    assert _sql_family_ok(
        "How many AIS fixes are recorded for MSC LEA II?",
        "ssb:table:fixes",
        "fixes.csv",
    )
    assert not _sql_family_ok(
        "How many AIS fixes are recorded for MSC LEA II?",
        "ssb:table:ship-sightings",
        "ship-sightings.csv",
    )
    assert _sql_family_ok("What is the total tonnage?", "any", "any.csv")  # no family named
