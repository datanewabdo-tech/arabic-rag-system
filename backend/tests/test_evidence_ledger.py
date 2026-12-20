"""Phase 3.4/3.6 - evidence ledger, coverage and deterministic claim verification."""

from __future__ import annotations

from datetime import UTC, datetime

from app.evidence.model import Coverage, EvidenceLedger, FactType, Provenance
from app.evidence.verify import supported_only, verification_summary, verify_answer

PROV = Provenance(
    corpus="ssb",
    dataset="fixes",
    document_id="d1",
    source_record_id="fixes:row:1",
    file_name="fixes.csv",
    table="u1_t1",
    row="1",
)


def _ledger() -> EvidenceLedger:
    led = EvidenceLedger()
    led.add(
        FactType.OBSERVED,
        "MSC LEA II",
        "mmsi",
        "636018325",
        provenance=PROV,
        valid_time=datetime(2026, 12, 2, tzinfo=UTC),
        recorded_at=datetime(2026, 12, 15, tzinfo=UTC),
    )
    led.add(
        FactType.CALCULATED,
        "MSC LEA II",
        "distance_km",
        "1921.665",
        unit="km",
        provenance=Provenance(dataset="fixes", file_name="fixes.csv"),
    )
    return led


def test_ledger_records_type_time_and_provenance() -> None:
    led = _ledger()
    assert len(led.items) == 2
    assert {i.fact_type for i in led.items} == {FactType.OBSERVED, FactType.CALCULATED}
    assert led.by_subject("msc lea") == led.items
    assert led.identifiers() == {"636018325"}
    assert "1921.665" in led.numbers()
    summary = led.summary()
    assert summary["by_fact_type"] == {"OBSERVED": 1, "CALCULATED": 1}
    assert "fixes.csv" in summary["sources"]
    item = led.items[0]
    assert item.valid_time == datetime(2026, 12, 2, tzinfo=UTC)
    assert item.recorded_at == datetime(2026, 12, 15, tzinfo=UTC)
    assert "fixes.csv" in item.provenance.ref()


def test_verdicts_distinguish_supported_contradicted_uncertain_unsupported() -> None:
    led = EvidenceLedger()
    led.add(
        FactType.OBSERVED,
        "leave policy",
        "annual leave",
        "Annual leave is 30 days for all permanent employees.",
        provenance=PROV,
    )
    # Supported: the value is in the evidence.
    assert verify_answer("Annual leave is 30 days.", led).checks[0].verdict == "SUPPORTED"
    # Contradicted: same context, a different single value.
    bad = verify_answer("Annual leave is 21 days.", led)
    assert not bad.ok
    assert bad.checks[0].verdict == "CONTRADICTED"
    # Uncertain: related context but no conflicting value.
    led2 = EvidenceLedger()
    led2.add(
        FactType.OBSERVED,
        "travel policy",
        "per diem",
        "Per diem is paid for each travel day; see the finance policy.",
        provenance=PROV,
    )
    unc = verify_answer("Per diem is 999 SAR.", led2)
    assert not unc.ok and unc.checks[0].verdict == "UNCERTAIN"
    # Unsupported: nothing related at all.
    led3 = EvidenceLedger()
    led3.add(FactType.OBSERVED, "parking", "visitor", "Building B parking", provenance=PROV)
    uns = verify_answer("The vessel carried 777 containers.", led3)
    assert not uns.ok and uns.checks[0].verdict == "UNSUPPORTED"
    # Identifier confusion is a contradiction, not a mere omission.
    idbad = verify_answer("MMSI 311000246.", _ledger())
    assert idbad.checks[0].verdict == "CONTRADICTED"


def test_coverage_states_only_what_is_known() -> None:
    cov = Coverage(
        datasets_examined=["fixes", "vessel-events"],
        records_considered=120,
        time_available=(datetime(2026, 11, 10, tzinfo=UTC), datetime(2026, 12, 15, tzinfo=UTC)),
        truncated=True,
        missing_sources=["observations/gps"],
        limitations=["No live feed."],
    )
    en = " ".join(cov.statements("en"))
    assert "Datasets examined: fixes, vessel-events" in en
    assert "Records considered: 120" in en
    assert "Results were capped" in en
    assert "Not ingested: observations/gps" in en
    ar = " ".join(cov.statements("ar"))
    assert "مجموعات البيانات المفحوصة" in ar


def test_verified_answer_passes() -> None:
    answer = "MSC LEA II has MMSI 636018325 [1] and travelled 1921.665 km."
    v = verify_answer(answer, _ledger(), question="distance for MSC LEA II?", source_count=1)
    assert v.ok, v.unsupported


def test_unsupported_number_is_rejected() -> None:
    v = verify_answer("MSC LEA II travelled 9999 km.", _ledger(), source_count=1)
    assert not v.ok
    assert [c.claim for c in v.unsupported] == ["9999"]


def test_unsupported_identifier_is_rejected() -> None:
    v = verify_answer("MSC LEA II has MMSI 123456789.", _ledger(), source_count=1)
    assert not v.ok
    assert any(c.kind == "identifier" and not c.ok for c in v.checks)


def test_citation_must_exist() -> None:
    v = verify_answer("MMSI 636018325 [3]", _ledger(), source_count=2)
    assert not v.ok and v.unsupported[0].kind == "citation"


def test_supported_only_removes_the_bad_sentence() -> None:
    answer = "MMSI 636018325 is recorded. The vessel travelled 9999 km."
    v = verify_answer(answer, _ledger(), source_count=1)
    kept = supported_only(answer, v)
    assert "636018325" in kept
    assert "9999" not in kept
    assert verification_summary(v)["unsupported"] == 1


def test_report_is_empty_when_supported_and_short_otherwise() -> None:
    assert verify_answer("MMSI 636018325", _ledger()).report() == ""
    note = verify_answer("MMSI 636018325, 7777 km", _ledger()).report()
    assert "7777" in note
