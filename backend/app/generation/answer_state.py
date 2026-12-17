"""Helpers for answer verification that must not confuse notes with content.

The generation pipeline appends human-readable warnings *after* it has decided
whether the model produced an answer. These helpers make that boundary explicit:
a refusal or an empty completion remains a refusal even if a warning is attached,
and warning text never counts as answer content.
"""

from __future__ import annotations

import re

_NOT_FOUND_MARKERS = (
    "This information was not found in the available documents.",
    "لم يتم العثور على هذه المعلومة في المستندات المتاحة.",
)

# Explicit answer states (Phase 3.1.1): why an answer is absent or limited.
# Only the states the pipeline can actually determine are produced; the rest
# are documented categories used by reports and evaluation.
NO_MATCH = "no_match"
NOT_RETRIEVED = "not_retrieved"
NOT_PERMITTED = "not_permitted"
NOT_INGESTED = "not_ingested"
MISSING_INPUT = "missing_input"
OUT_OF_COVERAGE = "out_of_coverage"
RELATIONSHIP_UNESTABLISHED = "relationship_unestablished"
CONFLICTING_IDENTITY = "conflicting_identity"
CAUSE_NOT_RECORDED = "cause_not_recorded"
ANSWER_STATES = (
    NO_MATCH,
    NOT_RETRIEVED,
    NOT_PERMITTED,
    NOT_INGESTED,
    MISSING_INPUT,
    OUT_OF_COVERAGE,
    RELATIONSHIP_UNESTABLISHED,
    CONFLICTING_IDENTITY,
    CAUSE_NOT_RECORDED,
)
#: Full shapes of the notes the pipeline itself appends. Deliberately specific:
#: a model-written paragraph that merely starts with "Note:" or mentions a table
#: on a page is content, not a machine note.
_NOTE_PATTERNS = (
    re.compile(r"^note:\s*some numbers in the answer above", re.IGNORECASE),
    re.compile(r"^note:\s*the source page may be unreliable", re.IGNORECASE),
    re.compile(r"^the table on (page|sheet)\b.*could not be read reliably", re.IGNORECASE | re.S),
    re.compile(r"^تنبيه:\s*بعض الأرقام في الإجابة أعلاه"),
    re.compile(r"^تنبيه:\s*قد تكون الصفحة المصدر غير موثوقة"),
    re.compile(r"^تعذّرت قراءة الجدول في الصفحة.*بشكل موثوق", re.S),
)
_CITE = re.compile(r"\[(\d{1,3})\]")


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in (text or "").split("\n\n") if p.strip()]


def _is_note(paragraph: str) -> bool:
    return any(p.match(paragraph) for p in _NOTE_PATTERNS)


def split_answer(text: str) -> tuple[str, list[str]]:
    """Separate the model's answer body from appended machine-warning paragraphs."""
    paras = _paragraphs(text)
    return (
        "\n\n".join(p for p in paras if not _is_note(p)).strip(),
        [p for p in paras if _is_note(p)],
    )


def strip_notes(text: str) -> str:
    """Remove appended machine-note paragraphs, keeping the model's answer body."""
    return split_answer(text)[0]


def note_paragraphs(text: str) -> list[str]:
    """Return the appended machine-warning paragraphs (in their original order)."""
    return split_answer(text)[1]


def has_refusal(text: str) -> bool:
    """True when the answer body contains the fixed not-found sentence."""
    body = strip_notes(text)
    return any(marker in body for marker in _NOT_FOUND_MARKERS)


def refusal_only(text: str) -> bool:
    """True when the body is empty or is only the fixed refusal sentence."""
    body = _CITE.sub(" ", strip_notes(text)).strip()
    if not body:
        return True
    for marker in _NOT_FOUND_MARKERS:
        body = body.replace(marker, " ")
    return not body.strip()
