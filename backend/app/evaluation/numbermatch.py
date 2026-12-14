"""Number matching for evaluation scoring (never used by the answer path).

Compares an expected value with an answer text without being fooled by
formatting, and without accepting a number that is merely embedded in another:

* thousands separators and Arabic-Indic digits are normalised;
* ``74%`` matches ``74 percent`` (the unit word is not part of the token);
* signs count: ``(42)`` is -42, and -42 does not match 42;
* ``5`` does not match ``0.5`` and ``22`` does not match ``2.2`` (tokens, not
  substrings);
* small English and Arabic number words are understood (``eight`` / ``ثمانية``
  = 8, ``seventeen`` = 17);
* no unit conversion is assumed: ``1000`` does not match ``1 billion``.
"""

from __future__ import annotations

import re

from app.generation.safety import numbers


def _stem(tok: str) -> str:
    """Cheap stem shared with the answer checks: five Latin / four Arabic letters."""
    t = tok.lower()
    return t[:5] if t.isascii() else t[:4]

_WORD = re.compile(r"[A-Za-z]+|[\u0600-\u06FF]+")
_EN = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}
_AR = {
    "واحد": 1, "اثنان": 2, "اثنين": 2, "ثلاثة": 3, "أربعة": 4, "اربعة": 4, "خمسة": 5,
    "ستة": 6, "سبعة": 7, "ثمانية": 8, "تسعة": 9, "عشرة": 10, "عشر": 10, "عشرون": 20,
    "ثلاثون": 30, "أربعون": 40, "اربعون": 40, "خمسون": 50, "ستون": 60, "سبعون": 70,
    "ثمانون": 80, "تسعون": 90, "مائة": 100,
}
_AR_TEEN = {"عشر": 10}  # سبعة عشر = 7 + 10


def word_numbers(text: str) -> set[str]:
    """Numbers written as words (English and Arabic, small range)."""
    toks = [w.lower() for w in _WORD.findall(text or "")]
    out: set[str] = set()
    for i, w in enumerate(toks):
        if w in _EN:
            out.add(str(_EN[w]))
        if w in _AR:
            out.add(str(_AR[w]))
        if w in _AR_TEEN and i > 0 and toks[i - 1] in _AR and 1 <= _AR[toks[i - 1]] <= 9:
            out.add(str(_AR[toks[i - 1]] + 10))
    return out


def forms(text: str) -> set[str]:
    """Every numeric form of a text: digit tokens plus word numbers."""
    return set(numbers(text)) | word_numbers(text)


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    try:
        return float(a.replace(",", "")) == float(b.replace(",", ""))
    except ValueError:
        return False


def present(value: str, text: str) -> bool:
    """True when all numbers of ``value`` occur in ``text`` (word forms included)."""
    want = numbers(value)
    have = forms(text)
    if want:
        return all(any(_same(w, h) for h in have) for w in want)
    return " ".join(value.split()).lower() in " ".join((text or "").split()).lower()


def phrase_present(value: str, text: str, min_ratio: float = 0.8) -> bool:
    """True when most content stems of ``value`` occur in ``text``.

    Tolerates inflection ("automated" vs "automating", "households" vs
    "household") without accepting an unrelated sentence: 80 % of the expected
    content stems must be present.
    """
    want = {_stem(w) for w in _WORD.findall((value or "").lower()) if len(w) >= 3}
    if not want:
        return present(value, text)
    have = {_stem(w) for w in _WORD.findall((text or "").lower()) if len(w) >= 3}
    return len(want & have) / len(want) >= min_ratio
