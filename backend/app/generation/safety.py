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
