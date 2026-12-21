"""SSB question parsing and deterministic answer formatting (no database)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.core.corpus import corpus_of
from app.ssb.query import _find_vessel, _history_answer, _intent, _period
from app.ssb.structured import Fix, Vessel

NOV = datetime(2026, 11, 1, tzinfo=UTC)
DEC = datetime(2026, 12, 1, tzinfo=UTC)
VESSELS = [
    Vessel("mmsi:111111111", "111111111", "9162643", "ALPHA STAR"),
    Vessel("mmsi:222222222", "222222222", "9434735", "ALPHA DAWN"),
    Vessel("mmsi:333333333", "333333333", None, "BETA"),
]


def _fix(at: datetime, lat: float = 10.0, lon: float = 20.0, sog: float | None = 10.0) -> Fix:
    return Fix("mmsi:111111111", "111111111", at, lat, lon, sog=sog)


def test_intent_detection() -> None:
    assert (
        _intent("Show me the movement history of vessel ALPHA STAR during November") == "movement"
    )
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
    assert _find_vessel("vessel IMO 9434735", VESSELS)[0].name == "ALPHA DAWN"
    assert _find_vessel("ALPHA STAR", VESSELS)[0].name == "ALPHA STAR"
    match, candidates = _find_vessel("compare ALPHA STAR with ALPHA DAWN", VESSELS)
    assert match is None and len(candidates) == 2  # ambiguous: ask, never guess
    # An IMO that fails its check digit is not identity evidence (Phase 3.1G).
    assert _find_vessel("vessel IMO 1234570", VESSELS)[0] is None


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


def test_dataset_answer_distinguishes_ingested_and_available() -> None:
    from app.ssb.query import _dataset_answer

    entries = [
        {
            "dataset_id": "observations/news",
            "dataset_name_en": "news items",
            "dataset_name_ar": "أخبار",
            "ingestion_status": "ingested",
            "ingested_count": 3,
            "available_count": 20000,
            "source_total": 226522,
            "language_ingested": ["en"],
            "duplicate_of": "documents.jsonl",
            "source_type": "record_collection",
        },
        {
            "dataset_id": "observations/gps",
            "dataset_name_en": "GNSS interference cells",
            "dataset_name_ar": "خلايا تشويش GNSS",
            "ingestion_status": "not_ingested",
            "ingested_count": 0,
            "available_count": 10000,
            "source_total": 179330,
            "language": {"en": 10},
            "duplicate_of": "documents.jsonl",
            "source_type": "record_collection",
        },
    ]
    text = _dataset_answer(entries, "en")
    assert "observations/news" in text and "upstream 226522" in text
    assert "Not ingested (1): observations/gps" in text
    assert "SAMPLE counts" in text
    only = _dataset_answer(entries, "en", "not_ingested")
    assert "observations/gps" in only and "observations/news" not in only
    ar = _dataset_answer(entries, "ar")
    assert "غير مُدرجة" in ar


def test_coordinate_parsing_is_validated() -> None:
    from app.ssb.query import _coords

    assert _coords("within 10 km of 27.5, 33.0") == [(27.5, 33.0)]
    assert _coords("during 2026, 12") == []  # a date, not a coordinate
    assert _coords("coordinates 27, 33") == [(27.0, 33.0)]  # context allows integers
    assert _coords("at 190.0, 20.0") == []  # invalid latitude


def test_geo_answer_radius_and_bbox() -> None:
    from app.ssb.query import _geo_answer

    fixes = [_fix(NOV, 10.0, 20.0), _fix(NOV, 10.5, 20.5), _fix(NOV, 12.0, 22.0)]
    out = _geo_answer("find records within 100 km of 10.0, 20.0", "en", fixes, None, None, "all")
    assert out and "2 AIS fixes" in out[0]
    assert "no official maritime boundary" in out[0]
    box = _geo_answer("bounding box from 9.0,19.0 to 11.0,21.0", "en", fixes, None, None, "all")
    assert box and "2 AIS fixes" in box[0]
    assert _geo_answer("within 10 km of 10.0, 20.0", "en", [], None, None, "all") is None


def test_stats_answer_reports_sample_coverage() -> None:
    from app.ssb.query import _stats_answer

    fixes = [Fix("mmsi:111111111", "111111111", NOV, 10.0, 20.0, sog=8.0)]
    text = _stats_answer("Which vessel has the most AIS fixes?", "en", fixes, VESSELS)
    assert "ALPHA STAR" in text and "not the upstream totals" in text


def test_tracked_counts_are_labelled_by_dataset() -> None:
    """A count is only meaningful with the dataset it was counted in."""
    from app.ssb.query import _stats_answer

    fixes = [Fix("mmsi:111111111", "111111111", NOV, 10.0, 20.0, sog=8.0)]
    text = _stats_answer("How many vessels are tracked?", "en", fixes, VESSELS)
    assert "Tracked-vessel table (source tracked-vessels): 3 records" in text
    assert "3 distinct MMSI" in text and "2 distinct IMO" in text
    assert "AIS fixes dataset (source fixes.csv): 1 fixes" in text
    assert "1 distinct MMSI" in text and "1 vessels represented" in text
    ar = _stats_answer("كم سفينة متتبعة؟", "ar", fixes, VESSELS)
    assert "جدول السفن المتتبعة" in ar and "بيانات نقاط AIS" in ar


def test_name_associations_are_possible_not_identity() -> None:
    from app.ssb.query import name_associations

    v = Vessel("mmsi:1", "1", None, "ALPHA STAR")
    sightings = [
        {
            "id": "s1",
            "ship": "USS ALPHA STAR",
            "place": "Suez",
            "posted_at": "2026-12-02T18:10:00Z",
        },
        {"id": "s2", "ship": "OTHER SHIP", "place": "Red Sea", "posted_at": "2026-12-02T18:10:00Z"},
    ]
    fixes = [
        Fix("mmsi:1", "1", datetime(2026, 12, 2, 18, 5, tzinfo=UTC), 10, 20),
        Fix("mmsi:1", "1", datetime(2026, 12, 3, 18, 5, tzinfo=UTC), 10, 20),
    ]
    out = name_associations(v, sightings, fixes)
    assert len(out) == 1 and out[0]["id"] == "s1"
    assert out[0]["confidence"] == "possible" and out[0]["method"] == "name substring"
    assert out[0]["fixes_within_window"] == 1


def test_corpus_of_document_keys() -> None:
    assert corpus_of("ssb:obs:news:1") == "ssb"
    assert corpus_of("hr/policy_v1.docx") == "main"
    assert corpus_of("") == "main"


def test_named_vessel_detection_does_not_match_corpus_acronyms() -> None:
    from app.ssb.query import _VESSEL_NAMED

    assert _VESSEL_NAMED.search("What data is available for MSC LEA II?")
    assert _VESSEL_NAMED.search("vessel MMSI 636018325")
    assert not _VESSEL_NAMED.search("What datasets are included in the SSB sample?")
    assert not _VESSEL_NAMED.search("How many AIS fixes are in the dataset?")


def test_inventory_gate_keeps_vessel_and_content_questions(monkeypatch) -> None:
    from app.ssb import query as Q

    calls: list[str] = []

    def fake_inventory(session, roles):
        calls.append("inventory")
        return [{"dataset_id": "ais_fixes", "ingestion_status": "ingested"}]

    monkeypatch.setattr(Q, "dataset_inventory", fake_inventory)
    monkeypatch.setattr(Q, "load_ssb_tables", lambda session, roles, storage: {})

    assert (
        Q.compute("What data is available for MSC LEA II?", "en", [1], object(), object()) is None
    )
    assert (
        Q.compute(
            "How many vessels are represented in the AIS fixes dataset?",
            "en",
            [1],
            object(),
            object(),
        )
        is None
    )
    assert calls == []
    out = Q.compute("What datasets are included in the SSB sample?", "en", [1], object(), object())
    assert out is not None and calls == ["inventory"]
    calls.clear()
    ar = Q.compute("ما هي مجموعات البيانات المتاحة في نظام SSB؟", "ar", [1], object(), object())
    assert ar is not None and calls == ["inventory"]


def _fake_tables() -> dict[str, dict]:
    def meta(name: str, rows: list[dict]) -> dict:
        return {
            "rows": rows,
            "columns": [],
            "file_name": name,
            "version_id": "v1",
            "document_id": "d1",
            "sheet": "",
        }

    fixes = [
        {
            "vessel_key": "mmsi:111111111",
            "mmsi": "111111111",
            "at": "2026-11-01T00:00:00Z",
            "lat": 10.0,
            "lon": 20.0,
        },
        {
            "vessel_key": "mmsi:222222222",
            "mmsi": "222222222",
            "at": "2026-11-01T01:00:00Z",
            "lat": 10.0,
            "lon": 20.0,
        },
    ]
    vessels = [
        {"key": "mmsi:111111111", "mmsi": "111111111", "imo": "9000001", "name": "ALPHA STAR"},
        {"key": "mmsi:222222222", "mmsi": "222222222", "imo": None, "name": "BETA"},
    ]
    return {"fixes": meta("fixes.csv", fixes), "vessels": meta("tracked-vessels.csv", vessels)}


def test_dataset_counts_name_the_dataset_they_were_counted_in(monkeypatch) -> None:
    from app.ssb import query as Q

    monkeypatch.setattr(Q, "dataset_inventory", lambda session, roles: [])
    monkeypatch.setattr(Q, "load_ssb_tables", lambda session, roles, storage: _fake_tables())

    fixes = Q.compute(
        "How many vessels are represented in the AIS fixes dataset?",
        "en",
        [1],
        object(),
        object(),
    )
    assert fixes is not None
    assert "Vessels represented in AIS fixes: 2 distinct vessels" in fixes.text
    assert "source fixes.csv" in fixes.text

    tracked = Q.compute(
        "How many distinct MMSI identifiers are in tracked-vessels?",
        "en",
        [1],
        object(),
        object(),
    )
    assert tracked is not None
    assert "Distinct MMSI identifiers in tracked-vessels: 2" in tracked.text
    assert "Source: tracked-vessels.csv" in tracked.text


def test_latest_and_first_ais_fix_are_direct_answers(monkeypatch) -> None:
    """WS1: a vessel's latest fix must be answered from fixes, not from a document dump."""
    from app.ssb import query as Q

    tables = _fake_tables()
    tables["fixes"]["rows"] = [
        {"vessel_key": "mmsi:111111111", "mmsi": "111111111", "at": "2026-11-01T00:00:00Z", "lat": 10.0, "lon": 20.0},
        {"vessel_key": "mmsi:111111111", "mmsi": "111111111", "at": "2026-11-05T06:30:00Z", "lat": 10.5, "lon": 20.5},
    ]
    monkeypatch.setattr(Q, "load_ssb_tables", lambda session, roles, storage: tables)

    latest = Q.compute("When was the latest AIS fix recorded for ALPHA STAR?", "en", [1], object(), object())
    assert latest is not None
    assert "2026-11-05 06:30 UTC" in latest.text
    assert "Latest AIS fix" in latest.text
    assert len(latest.text) < 200  # a direct answer, not the history dump
    assert "First observed" not in latest.text

    first = Q.compute("ما أول تثبيت AIS للسفينة ALPHA STAR؟", "ar", [1], object(), object())
    assert first is not None
    assert "2026-11-01 00:00 UTC" in first.text
    assert "أقدم تثبيت AIS" in first.text


def test_coordinate_ranges_and_arabic_radius_are_parsed() -> None:
    from app.ssb.query import _coords, _geo_answer, _is_box_question, _is_geo_question

    question = "How many AIS fixes are within latitude 9 to 11 and longitude 19 to 21?"
    assert _is_geo_question(question) and _is_box_question(question)
    assert _coords(question) == [(9.0, 19.0), (11.0, 21.0)]
    fixes = [_fix(NOV, 10.0, 20.0), _fix(NOV, 12.0, 22.0)]
    box = _geo_answer(question, "en", fixes, None, None, "all")
    assert box and "Box: lat 9.0..11.0, lon 19.0..21.0" in box[0]
    assert "1 AIS fixes" in box[0]

    ar = "داخل خمسة كيلومترات من 31.9، 34.4"
    assert _coords(ar) == [(31.9, 34.4)]
    arabic_fix = _fix(NOV, 31.9, 34.4)
    out = _geo_answer(ar, "ar", [arabic_fix], None, None, "all")
    assert out and "5 كم" in out[0]


def test_named_area_boundary_only_for_spatial_questions(monkeypatch) -> None:
    from app.ssb import query as Q

    monkeypatch.setattr(Q, "dataset_inventory", lambda session, roles: [])
    monkeypatch.setattr(Q, "load_ssb_tables", lambda session, roles, storage: _fake_tables())

    spatial = Q.compute("Which vessels are inside the Red Sea?", "en", [1], object(), object())
    assert spatial is not None
    assert "No documented boundary geometry" in spatial.text

    reporting = Q.compute(
        "What information is reported about the Red Sea in the weekly maritime report?",
        "en",
        [1],
        object(),
        object(),
    )
    assert reporting is None or "No documented boundary geometry" not in reporting.text

    arabic = Q.compute(
        "ما الذي يقول تقرير البحر الأحمر عن السفن المصرية؟", "ar", [1], object(), object()
    )
    assert arabic is None or "لا توجد حدود موثقة" not in arabic.text


def test_period_labels_are_localised_in_arabic() -> None:
    from app.ssb.query import _localised_period

    assert _localised_period("all available fixes", "ar") == "كل نقاط AIS المتاحة"
    assert _localised_period("last 7 days", "ar") == "آخر 7 يومًا"
    assert _localised_period("2026-12", "ar") == "2026-12"
    assert _localised_period("all available fixes", "en") == "all available fixes"


def test_pipeline_prefilter_matches_failing_smoke_questions() -> None:
    from app.generation.pipeline import QueryPipeline

    for q in (
        "Show the movement history of MSC LEA II.",
        "What data is available for MSC LEA II?",
        "How many vessels are represented in the AIS fixes?",
        "Which events can be associated with MSC LEA II?",
        "كم عدد نقاط AIS المسجلة للسفينة MSC LEA II؟",
    ):
        assert QueryPipeline._SSB_QUESTION.search(q), q
