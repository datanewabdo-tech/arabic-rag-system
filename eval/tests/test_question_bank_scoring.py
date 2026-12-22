"""WS1.5: the value-level scorer must accept correct values and reject wrong ones."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ssb" / "question_bank"))

from scoring import score  # noqa: E402


def _src(n: int, name: str) -> SimpleNamespace:
    return SimpleNamespace(n=n, file_name=name)


def test_right_number_and_source_pass() -> None:
    out = score(
        expected_values={"mmsi": "636018325", "fixes": 4869},
        answer="MSC LEA II (MMSI 636018325) has 4,869 fixes [1].",
        sources=[_src(1, "fixes.csv")],
        source_evidence=["vessels/fixes.csv"],
    )
    assert out["passed"], out


def test_wrong_number_with_right_source_fails() -> None:
    out = score(
        expected_values={"fixes": 4869},
        answer="MSC LEA II has 4,868 fixes [1].",
        sources=[_src(1, "fixes.csv")],
        source_evidence=["vessels/fixes.csv"],
    )
    assert not out["passed"]
    assert any(k.startswith("fixes") for k in out["failed"])


def test_names_are_case_insensitive() -> None:
    out = score(expected_values={"vessel": "MSC LEA II"}, answer="msc lea ii: 4869 fixes", sources=[])
    assert out["passed"]


def test_missing_number_fails() -> None:
    out = score(expected_values={"count": 14}, answer="Several staff work there.", sources=[])
    assert not out["passed"]


def test_arabic_indic_digits_and_arabic_text_are_accepted() -> None:
    out = score(
        expected_values={"count": 30, "vessel": "MSC LEA II"},
        answer="السفينة MSC LEA II لديها ٣٠ تثبيتًا.",
        sources=[],
    )
    assert out["checks"].get("count=30") is True


def test_date_must_match() -> None:
    ok = score(expected_values={"deadline": "2026-06-30"}, answer="Deadline: 30 June 2026.", sources=[])
    bad = score(expected_values={"deadline": "2026-06-30"}, answer="Deadline: 30 June 2027.", sources=[])
    assert ok["checks"]["deadline=2026-06-30"] is True
    assert bad["checks"]["deadline=2026-06-30"] is False


def test_list_members_are_checked() -> None:
    expected = [{"mmsi": "636018325", "fixes": 4869}, {"mmsi": "311000246", "fixes": 1102}]
    full = score(expected_values=expected, answer="636018325: 4869; 311000246: 1102", sources=[])
    partial = score(expected_values=expected, answer="636018325: 4869", sources=[])
    assert full["passed"]
    assert not partial["passed"]


def test_tolerance_is_kind_specific() -> None:
    near = score(expected_values={"path_length_km": 1921.6646}, answer="1921.67 km", sources=[])
    far = score(expected_values={"path_length_km": 1921.6646}, answer="2000 km", sources=[])
    count = score(expected_values={"count": 14}, answer="15 records", sources=[])
    assert near["passed"] and not far["passed"] and not count["passed"]


def test_abstention_expected_and_given() -> None:
    ok = score(expected_values=None, answer="This information was not found.", expect_not_found=True)
    bad = score(expected_values=None, answer="It is 42.", expect_not_found=True)
    assert ok["passed"] and not bad["passed"]


def test_unexpected_abstention_fails():
    out = score(expected_values={"count": 14}, answer="Not found in the available documents.")
    assert not out["passed"]


def test_not_ingested_answer_is_accepted_for_that_category() -> None:
    out = score(
        expected_values={"area_sweep_records": 75},
        answer="area_sweeps is not ingested in this system.",
        not_ingested_expected=True,
    )
    assert out["passed"], out


def test_contamination_by_another_vessel_is_detected() -> None:
    out = score(
        expected_values={"mmsi": "636018325"},
        answer="MSC LEA II 636018325, and also 311000246.",
        known_mmsi={"636018325", "311000246"},
        sources=[],
    )
    assert out["checks"]["no_other_vessel_mmsi"] is False


def test_invalid_citation_fails() -> None:
    out = score(
        expected_values={"count": 1},
        answer="1 fix [9].",
        sources=[_src(1, "fixes.csv")],
    )
    assert out["checks"]["citations_valid"] is False


def test_citation_to_another_document_fails() -> None:
    out = score(
        expected_values={"count": 1},
        answer="1 fix [1].",
        sources=[_src(1, "other.csv")],
        source_evidence=["vessels/fixes.csv"],
    )
    assert out["checks"]["citation_supports_expected_source"] is False


def test_null_expected_values_are_skipped() -> None:
    out = score(expected_values={"imo": None, "flag": None}, answer="No identifiers recorded.", sources=[])
    assert not any(k.startswith(("imo", "flag")) for k in out["checks"])
