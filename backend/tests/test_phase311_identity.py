"""Phase 3.1.1F - adversarial identity tests for the inventory engine.

Uses the real identifier values found in the ingested SSB tables
(9046083, 9175078, 9247431, 9318400 each appear with two MMSI).
"""

from __future__ import annotations

import pytest

from app.ssb.inventory import (
    Inventory,
    Observation,
    assemble,
    imo_check_digit,
    normalize_imo,
    normalize_mmsi,
    normalize_name,
    observe,
)


def _obs(
    rid: str,
    *,
    dataset: str = "area-contacts",
    name: str | None = None,
    mmsi: object = None,
    imo: object = None,
) -> Observation:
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
    )


def _inventory(*observations: Observation) -> Inventory:
    inv = Inventory()
    for o in observations:
        observe(inv, o)
    return assemble(inv)


@pytest.mark.parametrize(
    ("imo", "a", "b"),
    [
        ("9046083", "341596002", "511100295"),
        ("9175078", "613004200", "667002253"),
        ("9247431", "613447808", "631010161"),
        ("9318400", "620800767", "677056900"),
    ],
)
def test_real_conflicting_imo_values_never_merge(imo: str, a: str, b: str) -> None:
    inv = _inventory(
        _obs("x", mmsi=a, imo=imo, name="VESSEL ONE"),
        _obs("y", mmsi=b, imo=imo, name="VESSEL TWO"),
    )
    assert len(inv.identities) == 1  # one component, but not a confirmed identity
    ident = next(iter(inv.identities.values()))
    assert ident.status == "IDENTITY_CONFLICT"
    assert ident.mmsi == {a, b}
    assert ident.imo == {imo}
    assert {o.classification for o in inv.observations} == {"IDENTITY_CONFLICT"}


def test_valid_checksum_does_not_confirm_assignment() -> None:
    # 9162643 is a valid IMO; two different hulls claiming it must stay a conflict.
    assert imo_check_digit("9162643")
    inv = _inventory(
        _obs("a", mmsi="111111111", imo="9162643"),
        _obs("b", mmsi="222222222", imo="9162643"),
    )
    ident = next(iter(inv.identities.values()))
    assert ident.status == "IDENTITY_CONFLICT"
    assert "CONFIRMED" not in ident.status


def test_exact_mmsi_with_conflicting_imo_is_a_conflict() -> None:
    inv = _inventory(
        _obs("a", mmsi="111111111", imo="9162643"),
        _obs("b", mmsi="111111111", imo="9434735"),
    )
    ident = next(iter(inv.identities.values()))
    assert ident.status == "IDENTITY_CONFLICT"
    assert ident.imo == {"9162643", "9434735"}


def test_same_name_on_several_identities_is_not_merged() -> None:
    inv = _inventory(
        _obs("a", mmsi="247411410", name="AURORA"),
        _obs("b", mmsi="668116291", name="AURORA"),
        _obs("c", dataset="ship-sightings", name="AURORA"),
    )
    assert len(inv.identities) == 2
    assert len(inv.name_index["aurora"]) == 2
    lead = next(o for o in inv.observations if o.record_id == "c")
    assert lead.classification == "POSSIBLE_MATCH"
    assert "ambiguous_name" in lead.flags
    assert lead.identity_id is None


def test_name_only_report_mention_is_not_identity() -> None:
    inv = _inventory(_obs("a", mmsi="636018325", name="MSC LEA II"),
                     _obs("r", dataset="ship-sightings", name="MSC LEA II"))
    mention = next(o for o in inv.observations if o.record_id == "r")
    assert mention.classification == "POSSIBLE_MATCH"
    assert mention.identity_id is None


@pytest.mark.parametrize(
    ("raw", "reason"),
    [("42738630", "8_digits"), ("12345", "5_digits")],
)
def test_short_mmsi_is_retained_but_never_joins(raw: str, reason: str) -> None:
    inv = _inventory(_obs("a", mmsi=raw, imo="9162643"))
    assert inv.mmsi_values[raw].valid is False
    assert inv.mmsi_values[raw].reason == reason
    ident = next(iter(inv.identities.values()))
    assert ident.mmsi == set()  # only the valid IMO identifies it


def test_invalid_imo_check_digit_is_retained_but_never_joins() -> None:
    inv = _inventory(_obs("a", mmsi="111111111", imo="1234570"),
                     _obs("b", mmsi="222222222", imo="1234570"))
    assert len(inv.identities) == 2
    assert all("invalid_imo" in o.flags for o in inv.observations)


def test_arabic_indic_and_persian_digits_normalize() -> None:
    ar = normalize_mmsi("٦٣٦٠١٨٣٢٥")
    assert ar is not None and ar.valid and ar.normalized == "636018325"
    fa = normalize_imo("۹۱۶۲۶۴۳")
    assert fa is not None and fa.valid and fa.normalized == "9162643"
    assert normalize_mmsi("٠٦٣٦٠١٨٣٢٥").normalized == "0636018325"  # type: ignore[union-attr]


def test_missing_identifiers_stay_unresolved() -> None:
    inv = _inventory(_obs("a"))
    assert not inv.identities
    assert inv.observations[0].classification == "UNRESOLVED"


def test_vessel_absent_from_datasets_has_no_identity() -> None:
    inv = _inventory(_obs("a", mmsi="636018325", name="MSC LEA II"))
    assert "mmsi:999999999" not in inv.identities
    assert not inv.name_index.get("unknown vessel")
