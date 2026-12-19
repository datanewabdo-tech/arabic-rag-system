"""Phase 3.7/3.8 - verifier rollout modes and coverage propagation."""

from __future__ import annotations

from types import SimpleNamespace

from app.evidence.model import Coverage
from app.generation.pipeline import Answer, SourceRef, _attach_coverage, apply_verification


def _answer(text: str, source_text: str = "MMSI 636018325. Distance 1921.665 km.") -> Answer:
    src = SourceRef(
        1,
        "section",
        "fixes.csv",
        "v1",
        "d1",
        page=1,
        chunk_ids=["c1"],
        text=source_text,
    )
    return Answer("q", "q", "en", "fact", text, False, [src], [1])


def test_off_mode_changes_nothing() -> None:
    a = _answer("MMSI 636018325, distance 9999 km.")
    out = apply_verification(a, "q", "off")
    assert out is a
    assert out.verification is None and out.text == "MMSI 636018325, distance 9999 km."


def test_observe_mode_records_without_visible_effect() -> None:
    a = _answer("MMSI 636018325, distance 9999 km.")
    before = (a.text, a.not_found, list(a.sources), a.answer_state)
    out = apply_verification(a, "q", "observe")
    assert (out.text, out.not_found, out.sources, out.answer_state) == before
    assert out.verification is not None
    assert out.verification["unsupported"] >= 1
    assert any(x["claim"] == "9999" for x in out.verification["unsupported_claims"])


def test_observe_mode_on_supported_answer() -> None:
    out = apply_verification(_answer("MMSI 636018325, 1921.665 km."), "q", "observe")
    assert out.verification is not None and out.verification["ok"] is True


def test_enforce_mode_removes_only_unsupported_sentences() -> None:
    a = _answer("MMSI 636018325 is recorded. The vessel travelled 9999 km.")
    out = apply_verification(a, "q", "enforce")
    assert "636018325" in out.text
    assert "The vessel travelled 9999 km" not in out.text  # the claim is removed
    assert "could not be verified" in out.text  # ... and honestly qualified
    assert out.not_found is False


def test_enforce_mode_abstains_when_nothing_is_supported() -> None:
    a = _answer("The vessel travelled 9999 km.", source_text="No numbers here.")
    out = apply_verification(a, "q", "enforce")
    assert out.not_found is True
    assert out.answer_state == "not_retrieved"
    assert "9999" not in out.text


def test_enforce_never_upgrades_an_answer() -> None:
    a = _answer("MMSI 123456789.", source_text="MMSI 636018325.")
    out = apply_verification(a, "q", "enforce")
    assert "123456789" not in out.text


def test_coverage_is_propagated_from_the_search_result() -> None:
    res = SimpleNamespace(
        coverage=Coverage(
            datasets_examined=["main", "ssb"], records_considered=12, result_limit=6
        )
    )
    a = _attach_coverage(_answer("x"), res, "en")
    assert a.coverage is not None
    assert any("Datasets examined: main, ssb" in line for line in a.coverage)
    assert any("Records considered: 12" in line for line in a.coverage)


def _settings():
    from app.core.settings import Settings

    return Settings()


def test_candidate_flag_defaults_are_staged_not_enforced() -> None:
    s = _settings()
    assert s.verifier_mode in ("off", "observe", "enforce")
    assert s.corrective_retrieval_mode in ("off", "shadow", "on")
    # The candidate must not default to enforcement without validation.
    assert s.verifier_mode != "enforce"
