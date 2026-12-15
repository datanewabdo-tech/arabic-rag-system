"""Answer-state boundary: machine warnings are never answer content."""

from __future__ import annotations

from app.generation.answer_state import (
    has_refusal,
    note_paragraphs,
    refusal_only,
    split_answer,
    strip_notes,
)
from app.generation.pipeline import NOT_FOUND, _finish

NUMBER_NOTE = (
    "Note: some numbers in the answer above could not be tied precisely to their source, "
    "or some values relevant to the question were not stated. Verify against the original "
    "table before relying on them."
)
QUALITY_NOTE = (
    "Note: the source page may be unreliable (corrupted extracted text): f.pdf 50. "
    "Check the original before relying on these details."
)
AR_NOTE = (
    "تنبيه: بعض الأرقام في الإجابة أعلاه لم يتمكن النظام من ربطها بمصدرها بدقة، "
    "أو أن بعض القيم المتعلقة بالسؤال لم تُذكر."
)


def test_strip_notes_removes_only_machine_notes() -> None:
    text = f"The quota is 2,037.10 million SDR [1].\n\n{NUMBER_NOTE}\n\n{QUALITY_NOTE}"
    assert strip_notes(text) == "The quota is 2,037.10 million SDR [1]."
    assert note_paragraphs(text) == [NUMBER_NOTE, QUALITY_NOTE]
    # Arabic notes are recognised too.
    assert strip_notes(f"الحصة 2,037.10 [1].\n\n{AR_NOTE}") == "الحصة 2,037.10 [1]."


def test_note_like_model_content_is_not_a_machine_note() -> None:
    # A model-written paragraph that merely starts like a note is content.
    for text in (
        "Note: the 2024 budget excludes grants.",
        "The table on page 5 shows revenue by quarter.",
    ):
        assert strip_notes(text) == text
        assert note_paragraphs(text) == []


def test_refusal_with_warning_is_still_a_refusal() -> None:
    text = f"{NOT_FOUND['en']}\n\n{NUMBER_NOTE}"
    assert has_refusal(text)
    assert refusal_only(text)
    assert split_answer(text)[0] == NOT_FOUND["en"]


def test_warning_only_completion_is_not_an_answer() -> None:
    a = _finish("q", "q", "en", "fact", f"{NUMBER_NOTE}\n\n{QUALITY_NOTE}", [], None)
    assert a.not_found is True
    assert a.text == NOT_FOUND["en"]


def test_refusal_with_warning_stays_not_found() -> None:
    a = _finish("q", "q", "ar", "fact", f"{NOT_FOUND['ar']}\n\n{AR_NOTE}", [], None)
    assert a.not_found is True
    assert a.text == NOT_FOUND["ar"]
