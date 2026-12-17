"""Deterministic identity-safety post-check for every answer route.

The check never guesses from capitalisation. It uses the SSB identity index
(valid MMSI/IMO components built from the stored structured records) and the
actual evidence text of the answer:

* a vessel name whose valid identifier is present in the evidence keeps its
  confirmed status;
* a name with no supporting identifier is labelled a name-only lead;
* a name shared by several identities is labelled ambiguous, with candidates;
* a name attached to conflicting identifiers is labelled a conflict.

Labels are appended once, in Arabic or English, and never remove content.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from app.ssb.inventory import Inventory, imo_check_digit

NAME_ONLY = "NAME_ONLY_LEAD"
AMBIGUOUS = "AMBIGUOUS_NAME"
CONFLICT = "IDENTITY_CONFLICT"

#: If the answer already carries a safety label, the post-check does not add more.
_PRESENT = (
    "not identity",
    "لا يثبت الهوية",
    "identity_conflict",
    "identity conflict",
    "ambiguous name",
    "اسم غامض",
    "do not merge",
    "لا تدمج",
    "possible association",
    "ارتباط محتمل",
    "several vessels match",
    "عدة سفن تطابق",
)
_ID_RE = re.compile(r"\b\d{9}\b|\b\d{7}\b")


@dataclass
class IdentityFinding:
    """One identity-safety issue found in an answer."""

    category: str
    name: str
    candidates: list[str] = field(default_factory=list)
    identifiers: list[str] = field(default_factory=list)
    display: str = ""


def _norm(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").split()).casefold()


def _identifiers(text: str | None) -> set[str]:
    out: set[str] = set()
    for m in _ID_RE.finditer(text or ""):
        value = m.group(0)
        if len(value) == 9 or imo_check_digit(value):
            out.add(value)
    return out


def _occurs(name: str, text: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text))


def identity_findings(answer: str, evidence: str, index: Inventory) -> list[IdentityFinding]:
    """Identity issues in ``answer`` given the evidence text and the identity index."""
    ans = _norm(answer)
    ids = _identifiers(f"{answer} {evidence}")
    found: dict[tuple[str, str], IdentityFinding] = {}
    for ident in index.identities.values():
        for name in ident.names:
            if len(name) < 3 or not _occurs(name, ans):
                continue
            candidates = sorted(index.name_index.get(name) or [])
            matched = [
                index.identities[c]
                for c in candidates
                if ids & (index.identities[c].mmsi | index.identities[c].imo)
            ]
            display = ident.original_names.get(name, name)
            if any(i.status == "IDENTITY_CONFLICT" for i in matched):
                all_ids = sorted({x for i in matched for x in (i.mmsi | i.imo)})
                found.setdefault(
                    (CONFLICT, name),
                    IdentityFinding(CONFLICT, name, candidates, all_ids, display),
                )
            elif len(matched) == 1:
                continue  # confirmed identifier link in the evidence
            elif len(candidates) > 1:
                found.setdefault(
                    (AMBIGUOUS, name), IdentityFinding(AMBIGUOUS, name, candidates, display=display)
                )
            else:
                found.setdefault((NAME_ONLY, name), IdentityFinding(NAME_ONLY, name, display=display))
    for obs in index.observations:
        if obs.classification != "NAME_ONLY_MENTION" or not obs.name_normalized:
            continue
        if _occurs(obs.name_normalized, ans):
            found.setdefault(
                (NAME_ONLY, obs.name_normalized),
                IdentityFinding(
                    NAME_ONLY, obs.name_normalized, display=obs.name_original or obs.name_normalized
                ),
            )
    return list(found.values())


def already_labelled(answer: str) -> bool:
    """True when the answer already states an identity-safety caveat."""
    low = (answer or "").lower()
    return any(marker in low for marker in _PRESENT)


def render(findings: list[IdentityFinding], lang: str) -> str:
    """Short Arabic or English safety paragraph for the findings."""
    ar = lang == "ar"
    lines: list[str] = []
    name_only = sorted({f.display or f.name for f in findings if f.category == NAME_ONLY})
    if name_only:
        names = ", ".join(name_only[:8])
        lines.append(
            (
                f"مؤشر قائم على تطابق الاسم فقط — لا يثبت الهوية: {names} وردت في الإجابة، "
                "لكن الأدلة المطابقة لا تتضمن معرّفًا صالحًا؛ تطابق الاسم لا يثبت أن الجهة "
                "المذكورة هي نفس السفينة."
            )
            if ar
            else (
                f"NAME-ONLY LEAD — NOT IDENTITY: {names} appear in the answer, but the matched "
                "evidence contains no valid identifier; a name match does not establish that the "
                "reported vessel is the same vessel."
            )
        )
    for f in findings:
        if f.category != AMBIGUOUS:
            continue
        lines.append(
            (
                f'اسم غامض: "{f.name}" يطابق {len(f.candidates)} هوية مرشحة '
                f"({', '.join(f.candidates)}). الاسم وحده لا يحدد سفينة واحدة."
            )
            if ar
            else (
                f'AMBIGUOUS NAME: "{f.name}" matches {len(f.candidates)} candidate identities '
                f"({', '.join(f.candidates)}). The name alone cannot identify a unique vessel."
            )
        )
    for f in findings:
        if f.category != CONFLICT:
            continue
        lines.append(
            (
                f'تعارض هوية — لا تدمج: "{f.name}" مرتبط بالمعرفات {", ".join(f.identifiers)}. '
                "لم تُدمج السجلات."
            )
            if ar
            else (
                f'IDENTITY CONFLICT — DO NOT MERGE: "{f.name}" is linked to '
                f'{", ".join(f.identifiers)}. The records are not merged.'
            )
        )
    return "\n".join(lines)
