"""Deterministic SSB vessel/identifier inventory (Phase 2.8)."""

from __future__ import annotations

import json

import pytest

from app.ssb.inventory import (
    Inventory,
    Observation,
    assemble,
    export_rows,
    normalize_callsign,
    normalize_imo,
    normalize_mmsi,
    normalize_name,
    observe,
    parse_request,
    parse_vessel_key,
    render,
    write_export,
)


def _obs(
    dataset: str = "fixes",
    rid: str = "r1",
    *,
    name: str | None = None,
    mmsi: object = None,
    imo: object = None,
    key: str | None = None,
    callsign: str | None = None,
    at: str | None = None,
) -> Observation:
    from app.ssb.structured import parse_time

    if key:
        kind, value = parse_vessel_key(key) or ("", "")
        if kind == "mmsi" and mmsi is None:
            mmsi = value
        if kind == "imo" and imo is None:
            imo = value
    name_original, name_normalized = normalize_name(name)
    return Observation(
        dataset=dataset,
        record_id=rid,
        document_key=f"ssb:table:{dataset}",
        file_name=f"{dataset}.csv",
        sheet="input",
        table="u1_t1",
        name_original=name_original,
        name_normalized=name_normalized,
        mmsi=normalize_mmsi(mmsi),
        imo=normalize_imo(imo),
        callsign=normalize_callsign(callsign),
        observed_at=parse_time(at),
    )


def _inventory(*observations: Observation) -> Inventory:
    inv = Inventory()
    for o in observations:
        inv.datasets_seen[o.dataset] = inv.datasets_seen.get(o.dataset, 0) + 1
        observe(inv, o)
    return assemble(inv)


# --------------------------------------------------------------------- normalize
def test_mmsi_normalization_and_validation() -> None:
    assert normalize_mmsi(None) is None
    assert normalize_mmsi("") is None
    assert normalize_mmsi(636018325).normalized == "636018325"
    assert normalize_mmsi(636018325.0).normalized == "636018325"
    assert normalize_mmsi("636 018 325").normalized == "636018325"
    spaced = normalize_mmsi("636 018 325")
    assert spaced is not None and spaced.valid and spaced.original == "636 018 325"
    leading = normalize_mmsi("042738630")  # text keeps the leading zero
    assert leading is not None and leading.valid and leading.normalized == "042738630"
    short = normalize_mmsi(42738630)
    assert short is not None and not short.valid and short.reason == "8_digits"
    assert short.normalized == "42738630"  # kept, never zero-padded
    assert normalize_mmsi("abc").valid is False  # type: ignore[union-attr]


def test_imo_normalization_and_check_digit() -> None:
    assert normalize_imo(9162643).valid  # type: ignore[union-attr]
    assert normalize_imo("IMO 9162643").normalized == "9162643"  # type: ignore[union-attr]
    assert not normalize_imo(1234570).valid  # type: ignore[union-attr]
    long = normalize_imo(108097800)
    assert long is not None and not long.valid and long.reason == "9_digits"
    assert normalize_imo(None) is None


def test_name_normalization_keeps_original() -> None:
    original, normalized = normalize_name("  MSC   LEA II ")
    assert original == "MSC   LEA II"  # exact original kept (outer space only trimmed)
    assert normalized == "msc lea ii"
    ar_original, ar_norm = normalize_name("السفينة  المصرية")
    assert ar_original == "السفينة  المصرية"
    assert ar_norm == "السفينة المصرية"
    assert normalize_name("   ") == (None, None)


def test_callsign_and_key_normalization() -> None:
    assert normalize_callsign(" d5 pf5 ") == "D5PF5"
    assert normalize_callsign("") is None
    assert parse_vessel_key("mmsi:636018325") == ("mmsi", "636018325")
    assert parse_vessel_key("IMO:9162643") == ("imo", "9162643")
    assert parse_vessel_key("name:FOO") is None


# ------------------------------------------------------------------------ build
def test_valid_identifiers_join_and_names_stay_leads() -> None:
    inv = _inventory(
        _obs("fixes", "f1", mmsi=636018325),
        _obs("tracked-vessels", "v1", mmsi=636018325, imo=9162643, name="MSC LEA II"),
        _obs("ship-sightings", "s1", name="MSC LEA II"),
        _obs("ship-sightings", "s2", name="UNKNOWN BOAT"),
        _obs("ais-contacts", "c1", mmsi=12345),
        _obs("fixes", "f2"),
    )
    assert len(inv.identities) == 1
    ident = next(iter(inv.identities.values()))
    assert ident.status == "CONFIRMED_IDENTIFIER"
    assert ident.mmsi == {"636018325"} and ident.imo == {"9162643"}
    classes = {o.record_id: o.classification for o in inv.observations}
    assert classes["f1"] == "CONFIRMED_IDENTIFIER"
    assert classes["v1"] == "CONFIRMED_IDENTIFIER"
    assert classes["s1"] == "POSSIBLE_MATCH"  # exact name of one identity: a lead only
    assert classes["s2"] == "NAME_ONLY_MENTION"
    assert classes["c1"] == "INVALID_IDENTIFIER"
    assert classes["f2"] == "UNRESOLVED"
    assert inv.observations[2].identity_id is None  # never attached to the identity
    stats = inv.stats()
    assert stats["identities"] == {"confirmed": 1, "conflicts": 0, "total_components": 1}
    assert stats["mmsi"]["invalid"] == 1
    assert stats["name_only_rows"] == 1


def test_conflicting_identifiers_are_preserved_not_merged_silently() -> None:
    inv = _inventory(
        _obs("tracked-vessels", "a", mmsi=613447808, imo=9247431),
        _obs("area-contacts", "b", mmsi=631010161, imo=9247431),
    )
    assert len(inv.identities) == 1
    ident = next(iter(inv.identities.values()))
    assert ident.status == "IDENTITY_CONFLICT"
    assert ident.mmsi == {"613447808", "631010161"}
    assert ident.imo == {"9247431"}
    assert {o.classification for o in inv.observations} == {"IDENTITY_CONFLICT"}


def test_invalid_imo_never_joins_two_vessels() -> None:
    inv = _inventory(
        _obs("ais-contacts", "a", mmsi=111111111, imo=1234570),  # bad check digit
        _obs("area-contacts", "b", mmsi=222222222, imo=1234570),
    )
    assert len(inv.identities) == 2
    assert all(i.status == "CONFIRMED_IDENTIFIER" for i in inv.identities.values())
    assert all("invalid_imo" in o.flags for o in inv.observations)


def test_ambiguous_name_is_a_possible_match_with_candidates() -> None:
    inv = _inventory(
        _obs("tracked-vessels", "a", mmsi=111111111, name="AURORA"),
        _obs("tracked-vessels", "b", mmsi=222222222, name="AURORA"),
        _obs("ship-sightings", "s", name="AURORA"),
    )
    sighting = next(o for o in inv.observations if o.record_id == "s")
    assert sighting.classification == "POSSIBLE_MATCH"
    assert "ambiguous_name" in sighting.flags
    assert len(inv.name_index["aurora"]) == 2


def test_duplicate_rows_are_observations_not_identities() -> None:
    inv = _inventory(
        _obs("fixes", "f1", mmsi=636018325),
        _obs("fixes", "f2", mmsi=636018325),
        _obs("vessel-events", "e1", key="mmsi:636018325"),
    )
    assert len(inv.identities) == 1
    ident = next(iter(inv.identities.values()))
    assert len(ident.observations) == 3
    assert ident.datasets == {"fixes", "vessel-events"}


def test_tracked_vessels_name_without_identifier_is_unresolved_name_only() -> None:
    inv = _inventory(_obs("tracked-vessels", "v", name="SOMETHING"))
    assert not inv.identities
    assert inv.observations[0].classification == "NAME_ONLY_MENTION"


# ------------------------------------------------------------------------ render
def test_pagination_is_explicit_and_total_is_reported() -> None:
    obs = [_obs("tracked-vessels", f"v{i}", mmsi=100000000 + i, name=f"SHIP {i}") for i in range(5)]
    inv = _inventory(*obs)
    inv.source_meta["tracked-vessels"] = {"file_name": "tracked-vessels.csv"}
    page1 = render(inv, {"kind": "confirmed"}, "en", page=1, page_size=2)
    assert "of 5" in page1.text and "Showing 1-2" in page1.text and "page 1 of 3" in page1.text
    page3 = render(inv, {"kind": "confirmed"}, "en", page=3, page_size=2)
    assert "Showing 5-5" in page3.text
    assert page3.source_file == "tracked-vessels.csv"


def test_arabic_and_english_render_the_same_counts() -> None:
    inv = _inventory(
        _obs("tracked-vessels", "a", mmsi=111111111, name="ALPHA"),
        _obs("tracked-vessels", "b", mmsi=222222222, name="BETA"),
    )
    en = render(inv, {"kind": "counts"}, "en", page_size=20)
    ar = render(inv, {"kind": "counts"}, "ar", page_size=20)
    assert "Confirmed vessels by identifier: 2" in en.text
    assert "2" in ar.text
    assert "السفن المؤكدة" in ar.text


def test_invalid_identifiers_are_shown_separately() -> None:
    inv = _inventory(
        _obs("ais-contacts", "a", mmsi=12345, imo=108097800),
        _obs("fixes", "b", mmsi=636018325),
    )
    out = render(inv, {"kind": "mmsi"}, "en", page_size=20)
    assert "Distinct valid MMSI values: 1; invalid: 1" in out.text
    assert "12345" in out.text
    imo = render(inv, {"kind": "imo"}, "en", page_size=20)
    assert "Distinct valid IMO values: 0; invalid: 1" in imo.text


# --------------------------------------------------------------------- routing
@pytest.mark.parametrize(
    ("question", "kind"),
    [
        ("Show all available vessel names in the SSB data.", "names"),
        ("Show all available MMSI numbers.", "mmsi"),
        ("Show all available IMO numbers.", "imo"),
        ("How many unique vessels are represented in the ingested SSB data?", "counts"),
        ("Which datasets contain information about MSC LEA II?", "vessel_datasets"),
        ("Which records contain MMSI 636018325?", "records"),
        ("Which vessels have confirmed identifiers?", "confirmed"),
        ("Which records mention a vessel by name without establishing its identity?", "name_only"),
        ("Are there conflicting identifiers associated with a vessel?", "conflicts"),
        ("How many records were examined, and how complete is the inventory?", "coverage"),
        ("Which vessel records appear in multiple datasets?", "multi_dataset"),
        ("Show the evidence and source records supporting MSC LEA II's identity.", "evidence"),
        ("اعرض جميع أسماء السفن المتاحة في بيانات SSB.", "names"),
        ("اعرض جميع أرقام MMSI.", "mmsi"),
        ("اعرض جميع أرقام IMO.", "imo"),
        ("كم عدد السفن الفريدة الموجودة في البيانات؟", "counts"),
        (
            "ما مجموعات البيانات التي تحتوي على معلومات عن هذه السفينة MSC LEA II؟",
            "vessel_datasets",
        ),
        ("ما السفن التي تم تأكيد هويتها؟", "confirmed"),
        ("ما السفن التي ورد ذكرها بالاسم فقط؟", "name_only"),
        ("هل توجد تعارضات في هوية السفن أو أرقامها؟", "conflicts"),
    ],
)
def test_inventory_questions_are_recognised(question: str, kind: str) -> None:
    req = parse_request(question)
    assert req is not None and req["kind"] == kind


@pytest.mark.parametrize(
    "question",
    [
        "How many vessels are tracked?",
        "How many distinct MMSI identifiers are in the AIS fixes?",
        "What MMSI and IMO identifiers are associated with the vessel MSC LEA II?",
        "Show me the movement history of vessel MSC LEA II during December 2026.",
        "Which vessels were recorded within 5 km of 31.9, 34.4?",
        "What is the position of MMSI 999999999?",
        "Which events can be associated with MSC LEA II?",
        "What datasets are included in the SSB sample?",
        "Which datasets contain vessel information?",
        "What data is available for MSC LEA II?",
    ],
)
def test_non_inventory_questions_are_not_stolen(question: str) -> None:
    assert parse_request(question) is None


def test_unauthorized_role_gets_no_counts() -> None:
    from app.ssb.inventory import answer

    out = answer(
        "Show all available MMSI numbers.",
        "en",
        object(),  # type: ignore[arg-type]  # not used: no roles means no rows
        [],
        object(),  # type: ignore[arg-type]
    )
    assert out is not None
    assert "No SSB structured records" in out.text
    assert "MMSI" not in out.text


# ---------------------------------------------------------------------- export
def test_all_vessels_request_is_recognised_in_both_languages() -> None:
    for q in ("Show all available SSB vessels", "اعرض جميع السفن المتاحة في SSB"):
        req = parse_request(q)
        assert req is not None and req["kind"] == "all_vessels", q


def test_all_vessels_renders_categories_and_explicit_page() -> None:
    inv = _inventory(
        _obs("tracked-vessels", "a", mmsi=111111111, imo=9111111, name="ALPHA"),
        _obs("tracked-vessels", "b", mmsi=222222222, name="BETA"),
    )
    out = render(inv, {"kind": "all_vessels"}, "en", page=1, page_size=1)
    assert "There is no single vessel total" in out.text
    assert "Confirmed vessels by identifier: 2" in out.text
    assert "Datasets examined: tracked-vessels" in out.text
    assert "Showing 1-1 of 2" in out.text
    ar = render(inv, {"kind": "all_vessels"}, "ar", page=1, page_size=20)
    assert "لا يوجد رقم واحد للسفن" in ar.text


def test_all_vessels_empty_inventory_is_explicit() -> None:
    out = render(Inventory(), {"kind": "all_vessels"}, "en", page_size=20)
    assert "There is no single vessel total" in out.text
    assert "Confirmed vessels by identifier: 0" in out.text
    assert "Identity conflicts (never merged): 0" in out.text


def test_export_matches_inventory(tmp_path) -> None:
    inv = _inventory(
        _obs("tracked-vessels", "a", mmsi=111111111, imo=9111111, name="ALPHA"),
        _obs("ais-contacts", "b", mmsi=12345),
    )
    rows = export_rows(inv, "identities")
    assert len(rows) == len(inv.identities)
    csv_path = tmp_path / "ids.csv"
    n = write_export(inv, "mmsi", "csv", csv_path)
    assert n == len(inv.mmsi_values)
    json_path = tmp_path / "ids.json"
    assert write_export(inv, "mmsi", "json", json_path) == n
    assert len(json.loads(json_path.read_text(encoding="utf-8"))) == n
    mmsi_rows = export_rows(inv, "mmsi")
    assert any(r["valid"] is False for r in mmsi_rows)
