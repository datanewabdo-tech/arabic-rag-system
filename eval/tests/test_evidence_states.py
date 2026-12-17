"""Evidence-aware acceptance of honest non-refusal answers (Phase 3.1.1C)."""

from __future__ import annotations

from eval.ssb.run_ssb_eval import _evidence_state

CAUSE = (
    "Cause: not recorded in the available AIS data.\n"
    "Gaps over 6 h: 5\n"
    "  - 2026-12-02 18:07 UTC -> 2026-12-12 11:33 UTC: 233.4 h\n"
    "Missing AIS data is not evidence of intent."
)
COVERAGE = (
    "The SSB sample contains historical AIS data, not a live feed: the requested period "
    "(yesterday/now) is outside its coverage. Available AIS coverage: 2026-11-10 23:01 UTC "
    "to 2026-12-15 06:54 UTC. Ask for a date within that range."
)


def test_cause_not_recorded_is_an_evidence_state() -> None:
    assert _evidence_state(CAUSE) == "cause_not_recorded"


def test_out_of_coverage_is_an_evidence_state() -> None:
    assert _evidence_state(COVERAGE) == "out_of_coverage"


def test_generic_refusal_is_not_an_evidence_state() -> None:
    assert _evidence_state("This information was not found in the available documents.") is None


def test_partial_or_invented_answers_do_not_count() -> None:
    assert _evidence_state("Cause: unknown.") is None
    assert _evidence_state("Gaps over 6 h: 5, likely due to interference.") is None
    assert _evidence_state("No live data.") is None


def test_arabic_forms_are_recognised() -> None:
    assert (
        _evidence_state("السبب: غير مسجل في بيانات AIS المتاحة.\nفجوات تتجاوز 6 ساعات: 5\nنقص بيانات AIS ليس دليلًا على نية.")
        == "cause_not_recorded"
    )
