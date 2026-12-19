"""Deterministic claim verification between the evidence ledger and the answer.

The LLM never validates its own claims: every number, identifier and citation
in the answer is checked against evidence the request actually holds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.evidence.model import EvidenceLedger
from app.generation.safety import numbers

_ID_RE = re.compile(r"\b\d{9}\b|\b\d{7}\b")
_CITE_RE = re.compile(r"\[(\d{1,3})\]")
_SENT_SPLIT = re.compile(r"(?<=[.!?؟])\s+|\n+")
#: Code-generated safety labels and coverage warnings are not claims quoted from
#: documents. Enforce mode must not delete them as unsupported source claims.
_MACHINE_NOTE = re.compile(
    r"^(?:"
    r"Note|تنبيه|Scope|Available raw rows|الصفوف الخام المتاحة|Coverage note|"
    r"Datasets examined|مجموعات البيانات المفحوصة|Records considered|"
    r"السجلات التي جرى النظر فيها|Not ingested|مصادر غير مُدخلة|"
    r"AMBIGUOUS NAME|IDENTITY CONFLICT|The name alone cannot identify|"
    r"اسم غامض|تعارض الهوية|الاسم وحده لا يحدد|The table on page|تعذّرت قراءة الجدول|"
    r"Check the original|Verify against the original|تحقق من الأصل|تحقق من الجدول"
    r")",
    re.IGNORECASE,
)


def _is_machine_note(sentence: str) -> bool:
    """True for deterministic safety/limitation annotations, not source claims."""
    return bool(_MACHINE_NOTE.match((sentence or "").strip()))


@dataclass
class ClaimCheck:
    """One checked claim."""

    kind: str  # number | identifier | citation
    claim: str
    ok: bool
    reason: str = ""
    evidence_ids: list[str] = field(default_factory=list)
    sentence: str = ""


@dataclass
class Verification:
    """All claim checks for one answer."""

    checks: list[ClaimCheck] = field(default_factory=list)

    @property
    def unsupported(self) -> list[ClaimCheck]:
        return [c for c in self.checks if not c.ok]

    @property
    def ok(self) -> bool:
        return not self.unsupported

    def failed_sentences(self) -> set[str]:
        return {c.sentence for c in self.unsupported if c.sentence}

    def report(self, lang: str = "en") -> str:
        """Short note for the user, empty when everything is supported."""
        if self.ok:
            return ""
        bad = self.unsupported
        if lang == "ar":
            return (
                "تنبيه: لم يتم التحقق من الادعاءات التالية في الأدلة: "
                + "; ".join(f"{c.kind} {c.claim}" for c in bad[:8])
                + "."
            )
        return (
            "Note: these claims could not be verified against the evidence: "
            + "; ".join(f"{c.kind} {c.claim}" for c in bad[:8])
            + "."
        )


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text or "") if s and s.strip()]


def verify_answer(
    answer: str,
    ledger: EvidenceLedger,
    *,
    question: str = "",
    source_count: int | None = None,
) -> Verification:
    """Check every number, identifier and [n] citation in ``answer``.

    Numbers must exist in the ledger or in the question itself (the question is
    the user's input, not a generated claim). Identifiers must exist in the
    ledger. Citation markers must not exceed the number of offered sources.
    """
    known_numbers = ledger.numbers() | set(numbers(question))
    known_ids = ledger.identifiers()
    checks: list[ClaimCheck] = []
    for sentence in _sentences(answer):
        if _is_machine_note(sentence):
            continue
        for n in numbers(sentence):
            owners = [i.id for i in ledger.items if n in i.numbers()]
            checks.append(
                ClaimCheck(
                    "number",
                    n,
                    bool(owners) or n in set(numbers(question)),
                    "" if owners else "not in the evidence",
                    owners[:5],
                    sentence,
                )
            )
        for token in _ID_RE.findall(sentence):
            owners = [i.id for i in ledger.items if token in i.identifiers()]
            checks.append(
                ClaimCheck(
                    "identifier",
                    token,
                    bool(owners),
                    "" if owners else "identifier not in the evidence",
                    owners[:5],
                    sentence,
                )
            )
        if source_count is not None:
            for marker in _CITE_RE.findall(sentence):
                n = int(marker)
                checks.append(
                    ClaimCheck(
                        "citation",
                        f"[{n}]",
                        1 <= n <= source_count,
                        "" if 1 <= n <= source_count else f"only {source_count} sources",
                        [],
                        sentence,
                    )
                )
    return Verification(checks)


def supported_only(answer: str, verification: Verification) -> str:
    """Remove failed sentences while preserving the original line structure.

    Joining kept sentences with spaces used to flatten bulleted/tabular answers
    into one paragraph, which destroyed citations and was reported as content
    loss even when no claim was removed.
    """
    bad = verification.failed_sentences()
    if not bad:
        return answer
    parts = re.split(r"((?<=[.!?؟])\s+|\n+)", answer or "")
    kept: list[str] = []
    for i in range(0, len(parts), 2):
        sentence = parts[i].strip()
        if sentence and sentence not in bad and not _is_machine_note(sentence):
            kept.append(parts[i] + (parts[i + 1] if i + 1 < len(parts) else ""))
        elif _is_machine_note(sentence):
            kept.append(parts[i] + (parts[i + 1] if i + 1 < len(parts) else ""))
    return "".join(kept).strip()


def verification_summary(verification: Verification) -> dict[str, Any]:
    """Machine-readable result for evaluation artefacts."""
    return {
        "ok": verification.ok,
        "checked": len(verification.checks),
        "unsupported": len(verification.unsupported),
        "unsupported_claims": [
            {"kind": c.kind, "claim": c.claim, "sentence": c.sentence[:200]}
            for c in verification.unsupported
        ],
    }
