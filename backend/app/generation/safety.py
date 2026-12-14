"""Deterministic post-generation safety checks.

* **Foreign script**: an Arabic (or English) answer that contains letters of an
  unrelated script - Cyrillic, CJK, Greek, Hebrew, ... - is a known failure of
  small multilingual models. The caller retries once, then strips the offending
  tokens.
* **Unsupported numbers**: every number in the answer (year, article number,
  amount) must appear in the retrieved passages or in the question. Numbers the
  model invented are reported so the caller can warn instead of passing them
  silently.

Latin letters are never "foreign": English terms, codes and names are allowed in
Arabic answers (and Arabic source names in English ones). No dependency.
"""

from __future__ import annotations

import re
import unicodedata

#: Script name prefixes (from unicodedata.name) that count as foreign.
_FOREIGN_SCRIPTS = (
    "CYRILLIC",
    "GREEK",
    "HEBREW",
    "CJK",
    "HIRAGANA",
    "KATAKANA",
    "HANGUL",
    "DEVANAGARI",
    "THAI",
    "BENGALI",
    "TAMIL",
    "GUJARATI",
    "TELUGU",
    "KANNADA",
    "MALAYALAM",
    "MYANMAR",
    "KHMER",
    "LAO",
    "TIBETAN",
    "GEORGIAN",
    "ARMENIAN",
    "ETHIOPIC",
    "CHEROKEE",
    "SYRIAC",
    "THAANA",
)

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_THOUSANDS = re.compile(r"(?<=\d)[,٬](?=\d{3}(?!\d))")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_CITE = re.compile(r"\[\d{1,3}\]")
_COUNTER = re.compile(r"^\s*\d{1,3}[.)]\s+", re.MULTILINE)
_ARABIC_LETTER = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]")
_LATIN_LETTER = re.compile(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]")


def foreign_script_chars(text: str) -> list[str]:
    """Letters of an unrelated script (CJK, Cyrillic, Greek, Hebrew, ...)."""
    bad: list[str] = []
    for ch in text or "":
        if unicodedata.category(ch)[0] != "L":
            continue
        if unicodedata.name(ch, "").startswith(_FOREIGN_SCRIPTS):
            bad.append(ch)
    return bad


def _bad_token(tok: str) -> bool:
    """A token with a foreign-script letter or mixing Arabic and Latin letters.

    Mixed tokens are the observed garbling shape ("hạئة" for "الحاطة"); real
    tokens are single-script, so this does not hit names or codes like UNVIM.
    """
    return bool(foreign_script_chars(tok)) or bool(
        _ARABIC_LETTER.search(tok) and _LATIN_LETTER.search(tok)
    )


def bad_script_tokens(text: str) -> list[str]:
    """Whitespace tokens the answer-safety check considers corrupted."""
    return [tok for tok in (text or "").split() if _bad_token(tok)]


def has_foreign_script(text: str) -> bool:
    """True when any token carries a foreign script or mixes Arabic and Latin."""
    return bool(bad_script_tokens(text))


def strip_foreign_tokens(text: str) -> str:
    """Whitespace tokens containing a foreign-script letter removed."""
    lines = []
    for line in (text or "").splitlines():
        kept = [tok for tok in line.split(" ") if not _bad_token(tok)]
        lines.append(" ".join(kept).rstrip())
    return "\n".join(lines).strip()


def numbers(text: str) -> list[str]:
    """Numeric tokens, citation markers and list counters removed, digits unified."""
    t = _CITE.sub(" ", text or "")
    t = _COUNTER.sub("", t)
    t = t.translate(_DIGITS)
    t = _THOUSANDS.sub("", t)
    return _NUM.findall(t)


def unsupported_numbers(answer: str, passages: list[str], question: str = "") -> list[str]:
    """Numbers of the answer that appear neither in the passages nor in the question."""
    known = set(numbers(question))
    for p in passages:
        known.update(numbers(p))
    return sorted({n for n in numbers(answer) if n not in known})


_SENTENCE = re.compile(r"(?<=[.!?؟؛])\s+|\n+")
_WORD = re.compile(r"[A-Za-z0-9]+|[\u0600-\u06FF]+")
#: Words too common to identify a table row from a question.
_STOP = {
    "the", "and", "for", "from", "with", "what", "which", "how", "many", "much", "are",
    "was", "were", "does", "did", "that", "this", "there", "their", "under", "per",
    "في", "من", "على", "عن", "ما", "هي", "هو", "كم", "عدد", "التي", "الذي", "إلى",
    "الى", "مع", "بين", "عام", "سنة", "وفق", "حسب", "كيف", "هل", "كان", "كانت",
}


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text or "") if s and s.strip()]


def number_conflicts(
    answer: str, passages: list[str], question: str = ""
) -> list[dict[str, str | int | list[int]]]:
    """Numbers a sentence states that the passages it cites do not contain.

    Set membership over the whole source list is blind to misattribution: a
    sentence can say "0.27" while citing the passage that only has 0.21, because
    both numbers exist somewhere. Each sentence is therefore checked against
    its own cited passages (all passages when it cites none).
    """
    q = set(numbers(question))
    per_passage = [set(numbers(p)) for p in passages]
    all_known = set(q)
    for p in per_passage:
        all_known |= p
    out: list[dict[str, str | int | list[int]]] = []
    for sent in _sentences(answer):
        nums = numbers(sent)
        if not nums:
            continue
        cited = [int(m) for m in re.findall(r"\[(\d{1,3})\]", sent)]
        cited_sets = [per_passage[n - 1] for n in cited if 1 <= n <= len(per_passage)]
        known = set(q)
        for cs in cited_sets:
            known |= cs
        if not cited_sets:
            known = all_known
        for n in nums:
            if n not in known:
                out.append({"sentence": sent.strip()[:200], "number": n, "cited": cited})
    return out


def table_coverage_gaps(
    answer: str, question: str, passages: list[str], max_gaps: int = 5
) -> list[dict[str, str | list[str]]]:
    """Table rows matched by the question whose numbers never appear in the answer.

    Catches dropped values that no presence check can see: the VAT answer kept
    0.27 for construction but lost 0.21 for crude oil, and 0.21 exists only in
    the answer's absence. A question term that matches a numeric row must be
    reflected by at least one of that row's numbers.
    """
    rows: list[list[str]] = []
    for p in passages:
        for line in (p or "").splitlines():
            if line.count("|") >= 2:
                rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    if not rows:
        return []
    row_nums = [set(numbers(" ".join(r))) for r in rows]
    have = set(numbers(answer))
    q_tokens = {w.lower() for w in _WORD.findall(question or "") if len(w) >= 3 and not w.isdigit()}
    q_tokens -= _STOP
    gaps: list[dict[str, str | list[str]]] = []
    seen: set[str] = set()

    def usable(tok: str, row: list[str], nums: set[str]) -> bool:
        """A row that really carries values for ``tok`` (not a caption/header row)."""
        if not nums:
            return False
        years_only = len(nums) >= 3 and all(
            n.isdigit() and len(n) == 4 and 1990 <= int(n) <= 2100 for n in nums
        )
        if years_only:
            return False  # a row of years only: a header, not a value row
        for cell in row:
            if tok not in cell.lower():
                continue
            cell_nums = set(numbers(cell))
            # The token's own cell holds all the numbers and is mostly prose: a caption.
            mostly_prose = not (nums - cell_nums) and len(cell) > 4 * max(
                len("".join(cell_nums)), 1
            )
            return not mostly_prose
        return False

    for tok in sorted(q_tokens):
        matched = [
            nums
            for r, nums in zip(rows, row_nums, strict=True)
            if usable(tok, r, nums)
        ]
        if not matched:
            continue
        expected = set().union(*matched)
        if have & expected:
            continue
        key = ",".join(sorted(matched[0])[:3])
        if key in seen:
            continue
        seen.add(key)
        gaps.append({"term": tok, "row_numbers": sorted(expected)[:6]})
        if len(gaps) >= max_gaps:
            break
    return gaps
