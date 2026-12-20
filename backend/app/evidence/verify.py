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
    """One checked claim.

    ``ok`` drives enforcement; ``verdict`` records the semantic class the
    deterministic checks can justify: SUPPORTED (found in evidence),
    CONTRADICTED (the evidence states a different value for the same context),
    UNCERTAIN (related evidence exists but does not settle the claim) or
    UNSUPPORTED (no related evidence at all).
    """

    kind: str  # number | identifier | citation
    claim: str
    ok: bool
    reason: str = ""
    evidence_ids: list[str] = field(default_factory=list)
    sentence: str = ""
    verdict: str = ""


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

    def by_verdict(self) -> dict[str, int]:
        """Count of checks per verdict (SUPPORTED included)."""
        out: dict[str, int] = {}
        for c in self.checks:
            out[c.verdict or ("SUPPORTED" if c.ok else "UNSUPPORTED")] = (
                out.get(c.verdict or ("SUPPORTED" if c.ok else "UNSUPPORTED"), 0) + 1
            )
        return out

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


_TOKEN = re.compile(r"[A-Za-z0-9]+|[\u0600-\u06FF]+")
_STOP = {
    "the", "and", "for", "are", "was", "were", "with", "that", "this", "from",
    "has", "have", "had", "not", "but", "its", "their", "there", "which", "what",
    "في", "من", "على", "إلى", "الى", "أن", "ان", "هو", "هي", "مع", "هذا", "هذه",
    "التي", "الذي", "كان", "كانت", "لا", "لم", "ما", "عن", "و",
}


def _content_tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN.findall(text or "") if len(t) >= 3 and t.lower() not in _STOP}


def _classify(
    kind: str, claim: str, sentence: str, ledger: EvidenceLedger, supported: bool
) -> str:
    """Semantic class justified by the deterministic evidence, never a guess of entailment."""
    if supported:
        return "SUPPORTED"
    if kind == "number" and _ID_RE.fullmatch(claim):
        # A 7/9-digit number is an identifier (MMSI/IMO): judge it as one.
        kind = "identifier"
    claim_tokens = _content_tokens(sentence)
    best_overlap = 0
    conflict = False
    for item in ledger.items:
        source = f"{item.subject} {item.predicate} {item.value}"
        overlap = len(claim_tokens & _content_tokens(source))
        best_overlap = max(best_overlap, overlap)
        if kind == "number":
            if overlap < 3:
                continue
            source_numbers = set(numbers(source))
            # One conflicting value in a passage that clearly discusses the same
            # claim is evidence the answer is wrong; many numbers are ambiguous.
            if claim not in source_numbers and len(source_numbers) == 1:
                conflict = True
        elif kind == "identifier":
            source_ids = item.identifiers()
            if overlap >= 1 and source_ids and claim not in source_ids:
                conflict = True
    if conflict:
        return "CONTRADICTED"
    if best_overlap >= 2:
        return "UNCERTAIN"
    return "UNSUPPORTED"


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
    checks: list[ClaimCheck] = []
    for sentence in _sentences(answer):
        if _is_machine_note(sentence):
            continue
        for n in numbers(sentence):
            owners = [i.id for i in ledger.items if n in i.numbers()]
            supported = bool(owners) or n in set(numbers(question))
            checks.append(
                ClaimCheck(
                    "number",
                    n,
                    supported,
                    "" if owners else "not in the evidence",
                    owners[:5],
                    sentence,
                    _classify("number", n, sentence, ledger, supported),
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
                    _classify("identifier", token, sentence, ledger, bool(owners)),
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
                        "SUPPORTED" if 1 <= n <= source_count else "UNSUPPORTED",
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
        if (sentence and sentence not in bad and not _is_machine_note(sentence)) or _is_machine_note(sentence):
            kept.append(parts[i] + (parts[i + 1] if i + 1 < len(parts) else ""))
    return "".join(kept).strip()


def verification_summary(verification: Verification) -> dict[str, Any]:
    """Machine-readable result for evaluation artefacts."""
    return {
        "ok": verification.ok,
        "checked": len(verification.checks),
        "unsupported": len(verification.unsupported),
        "verdicts": verification.by_verdict(),
        "unsupported_claims": [
            {"kind": c.kind, "claim": c.claim, "verdict": c.verdict, "sentence": c.sentence[:200]}
            for c in verification.unsupported
        ],
    }
