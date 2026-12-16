"""Cheap 'is this real text?' measure, shared by the unknown-format path and quality scoring.

Supported writing systems are the ones the product reads: Latin (English and
other Latin-script languages), Cyrillic (Russian, Ukrainian, ...) and Arabic
(including the Persian/Urdu letters, which live in the Arabic block). Anything
else - private-use code points, control characters, replacement characters,
stray symbol soup from decoding binary data - lowers the score.
"""

from __future__ import annotations

import re
import unicodedata

#: Ranges of the supported writing systems.
_SCRIPT_RANGES = (
    (0x0000, 0x024F),  # Latin (basic, extended, IPA)
    (0x0400, 0x04FF),  # Cyrillic (Russian, Ukrainian, Belarusian, ...)
    (0x0600, 0x06FF),  # Arabic (incl. Persian/Urdu letters)
    (0x0750, 0x077F),  # Arabic Supplement
    (0x08A0, 0x08FF),  # Arabic Extended-A
    (0xFB50, 0xFDFF),  # Arabic presentation forms-A
    (0xFE70, 0xFEFF),  # Arabic presentation forms-B
)

_ALLOWED = re.compile(
    r"[\w\s"
    r"\u0600-ۿݐ-ݿﭐ-﷿ﹰ-\ufeff"
    r"\u0400-\u04ff"  # Cyrillic
    r"\u200c\u200d"  # ZWNJ/ZWJ: legitimate inside Persian/Arabic/Indic words
    r".,;:!?%()\[\]{}\"'/\\\-–—_+=*&#@<>|~`^$€£¥"
    r"،؛؟٪٫٬·•…«»“”‘’]"
)


def supported_script(ch: str) -> bool:
    """True when ``ch`` belongs to Latin, Cyrillic or Arabic."""
    o = ord(ch)
    return any(lo <= o <= hi for lo, hi in _SCRIPT_RANGES)


def text_plausibility(text: str) -> float:
    """Share of characters that belong to normal text in a supported script (1.0 = all).

    Control characters, private-use code points, replacement characters (U+FFFD) and
    stray symbol soup from decoding binary data lower the score.
    """
    if not text:
        return 0.0
    good = 0
    for ch in text:
        if ch == "�":
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Co", "Cn", "Cs") and ch not in "\n\t\r":
            continue
        if _ALLOWED.match(ch) and (supported_script(ch) or ch.isspace() or ch in "\u200c\u200d"):
            good += 1
    return good / len(text)


def letter_share(text: str) -> float:
    """Share of non-space characters that are letters of a supported script."""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    letters = sum(1 for c in chars if c.isalpha() and supported_script(c))
    return letters / len(chars)
