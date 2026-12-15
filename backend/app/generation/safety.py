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
from typing import Any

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
_NUM = re.compile(r"(?<![\d.])-?\d+(?:[.,]\d+)*")
_PAREN_NEG = re.compile(r"\(\s*([\d.,]+)\s*\)")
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
    """Numeric tokens, citation markers and list counters removed, digits unified.

    A sign is kept when it belongs to the number: ``(42)`` and ``−42`` become
    ``-42``; a hyphen between digits (``3-5``, ``2020-21``) is a range, not a sign.
    """
    t = _CITE.sub(" ", text or "")
    t = _COUNTER.sub("", t)
    t = t.translate(_DIGITS)
    t = _PAREN_NEG.sub(r"-\1", t)
    t = t.replace("−", "-")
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
    "the",
    "and",
    "for",
    "from",
    "with",
    "what",
    "which",
    "how",
    "many",
    "much",
    "are",
    "was",
    "were",
    "does",
    "did",
    "that",
    "this",
    "there",
    "their",
    "under",
    "per",
    "في",
    "من",
    "على",
    "عن",
    "ما",
    "هي",
    "هو",
    "كم",
    "عدد",
    "التي",
    "الذي",
    "إلى",
    "الى",
    "مع",
    "بين",
    "عام",
    "سنة",
    "وفق",
    "حسب",
    "كيف",
    "هل",
    "كان",
    "كانت",
}


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text or "") if s and s.strip()]


def stem(tok: str) -> str:
    """Cheap cross-language-agnostic stem: first five letters/two Arabic letters."""
    t = tok.lower()
    return t[:5] if t.isascii() else t[:4]


def _row_label(cells: list[str], nums: set[str]) -> str:
    """The textual part of a table row (cells carrying no numbers of the row)."""
    return " ".join(c for c in cells if not numbers(c) or c.strip() not in nums)


def _table_rows(passages: list[str]) -> list[tuple[str, set[str], str]]:
    """(label, numbers, raw line) for every markdown table row in the passages."""
    rows: list[tuple[str, set[str], str]] = []
    for p in passages:
        for line in (p or "").splitlines():
            if line.count("|") >= 2:
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                nums = set(numbers(" ".join(cells)))
                if nums:
                    rows.append((_row_label(cells, nums), nums, line.strip()))
    return rows


def _match_stems(text: str) -> set[str]:
    return {stem(w) for w in _WORD.findall(text or "") if len(w) >= 3} - {stem(w) for w in _STOP}


def number_conflicts(
    answer: str,
    passages: list[str],
    question: str = "",
    unreliable: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Numbers a sentence states that its cited passages do not support.

    Set membership over the whole source list is blind to misattribution: a
    sentence can say "0.27" while citing the passage that only has 0.21, because
    both numbers exist somewhere. Each sentence is therefore checked against
    its own cited passages (all passages when it cites none), and a number that
    belongs to a different row than the row the sentence names is reported as
    ``misattributed`` (``ambiguous`` when several rows share it and none matches).

    ``unreliable`` holds source numbers whose table structure is unreliable:
    a number supported only by those is reported as ``unreliable``.
    """
    q = set(numbers(question))
    per_passage = [set(numbers(p)) for p in passages]
    all_known = set(q)
    for p in per_passage:
        all_known |= p
    rows = _table_rows(passages)
    unreliable = unreliable or set()
    out: list[dict[str, Any]] = []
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
        match = _match_stems(sent) | _match_stems(question)
        reliable_sets = [
            per_passage[i - 1] for i in range(1, len(per_passage) + 1) if i not in unreliable
        ]
        for n in nums:
            kind = "unsupported" if n not in known else ""
            if (
                not kind
                and cited
                and all(c in unreliable for c in cited)
                and not any(n in rs for rs in reliable_sets)
            ):
                # Only when NO reliable source supports it: a prose statement on a
                # clean page must not be discarded because another cited page is bad.
                kind = "unreliable"
            if not kind and rows:
                with_n = [lab for lab, ns, _ in rows if n in ns]
                if with_n:
                    if any(_match_stems(lab) & match for lab in with_n):
                        kind = ""
                    else:
                        other = [
                            lab for lab, ns, _ in rows if n not in ns and _match_stems(lab) & match
                        ]
                        if other:
                            kind = "misattributed"
                        elif len({stem(lab) for lab in with_n}) > 1:
                            kind = "ambiguous"
            if kind:
                out.append(
                    {"sentence": sent.strip()[:200], "number": n, "cited": cited, "kind": kind}
                )
        # Reporting-period attribution: a year the sentence states must exist in the
        # passages it cites. A 2040 figure taken from a table ending in 2029/30 is
        # otherwise indistinguishable from a real one (the value exists somewhere).
        sent_years = set(re.findall(r"\b((?:19|20)\d{2})\b", sent))
        if sent_years:
            cited_text = (
                " ".join(passages[n - 1] for n in cited if 1 <= n <= len(passages))
                if cited
                else " ".join(passages)
            )
            known_years = set(re.findall(r"\b((?:19|20)\d{2})\b", cited_text))
            for y in sorted(sent_years - known_years):
                out.append(
                    {"sentence": sent.strip()[:200], "number": y, "cited": cited, "kind": "period"}
                )
            # Row-level period: the number and the stated year must occur in the SAME
            # row. Page-level presence is not enough (2040 can appear elsewhere on it).
            for n in nums:
                row_years: set[str] = set()
                for _lab, ns, raw in rows:
                    if n in ns:
                        row_years |= set(re.findall(r"\b((?:19|20)\d{2})\b", raw))
                if row_years and not (sent_years & row_years):
                    out.append(
                        {
                            "sentence": sent.strip()[:200],
                            "number": n,
                            "cited": cited,
                            "kind": "period_row",
                        }
                    )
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
        want = stem(tok)
        for cell in row:
            if want not in {stem(w) for w in _WORD.findall(cell)}:
                continue
            cell_nums = set(numbers(cell))
            # The token's own cell holds all the numbers and is mostly prose: a caption.
            mostly_prose = not (nums - cell_nums) and len(cell) > 4 * max(
                len("".join(cell_nums)), 1
            )
            return not mostly_prose
        return False

    for tok in sorted(q_tokens):
        matched = [nums for r, nums in zip(rows, row_nums, strict=True) if usable(tok, r, nums)]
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


#: Words that ask for a legal instrument's attribution ("which resolution listed...?").
_DESIGNATION = re.compile(
    r"\b(listed|designated|classified|labell?ed)\b|أدرج|مدرج|صنّف|صنف|مصنف", re.IGNORECASE
)
_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
_SHORT_NUMBER = re.compile(r"(?<![\d.])(\d{2,4})(?![\d.])")
_REF_LINE = re.compile(r"(?<=[.!?؟؛])\s+")


def _ref_lines(text: str) -> list[str]:
    """Lines and sentences of a passage, small enough to attribute one reference."""
    out: list[str] = []
    for line in (text or "").splitlines():
        out.extend(x.strip() for x in _REF_LINE.split(line) if x.strip())
    return out


def _ref_pairs(text: str) -> list[tuple[str, str]]:
    """(instrument number, year) pairs stated inside one line.

    A resolution number is any 2-4 digit number that is not itself a year; it is
    paired only with a year on the SAME line, so a number from one bullet is
    never combined with a year from another.
    """
    pairs: list[tuple[str, str]] = []
    for line in _ref_lines(text):
        years = _YEAR.findall(line)
        if len(years) != 1:
            continue
        nums = [n for n in _SHORT_NUMBER.findall(line) if n != years[0]]
        pairs.extend((n, years[0]) for n in nums)
    return pairs


def designation_conflicts(
    answer: str, passages: list[str], query_text: str
) -> list[dict[str, Any]]:
    """Instrument-year pairs attributed against the line that matches the question.

    A question such as "which resolution listed X as Y?" has one action. When the
    answer names an instrument, the passage line carrying that instrument should
    be the line that matches the question's wording. If a different instrument's
    line matches clearly better, the answer may have taken the number from one
    bullet and the action from another (or from a bibliography entry).

    ``query_text`` may include a cross-lingual translation: it is only used to
    locate the relevant line, never to require a value. Returns one entry per
    suspicious pair with the better-matching alternative quoted.
    """
    if not _DESIGNATION.search(query_text or ""):
        return []
    q_stems = _match_stems(query_text)
    if not q_stems:
        return []
    # The word that names the action ("listed", "أدرج") is what distinguishes the
    # instrument that did it from instruments merely mentioned nearby.
    action_stems: set[str] = set()
    for m in _DESIGNATION.finditer(query_text):
        action_stems |= _match_stems(m.group(0))
    lines = [ln for p in passages for ln in _ref_lines(p)]
    if not lines:
        return []

    def score(stems: set[str]) -> int:
        return sum(3 if x in action_stems else 1 for x in stems & q_stems)

    line_stems = [(ln, _match_stems(ln)) for ln in lines]
    out: list[dict[str, Any]] = []
    for sent in _sentences(answer):
        for n, year in _ref_pairs(sent):
            own = [
                score(st)
                for ln, st in line_stems
                if re.search(rf"(?<![\d.]){re.escape(n)}(?![\d.])", ln)
            ]
            if not own:
                continue
            chosen = max(own)
            best: tuple[int, str, str] | None = None
            for ln, st in line_stems:
                for m, _y in _ref_pairs(ln):
                    if m == n:
                        continue
                    sc = score(st)
                    if best is None or sc > best[0]:
                        best = (sc, m, ln)
            # Only when the alternative line actually states the asked action
            # (>= 3) and beats the answer's own line by more than a generic word.
            if best is not None and best[0] >= 3 and best[0] > chosen + 1:
                out.append(
                    {
                        "sentence": sent.strip()[:200],
                        "number": n,
                        "year": year,
                        "alternative": best[1],
                        "alternative_line": best[2][:300],
                        "kind": "designation",
                    }
                )
    return out
