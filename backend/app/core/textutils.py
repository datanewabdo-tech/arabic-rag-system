"""Line-level repetition checks for LLM output (Qwen3 answer loops).

Qwen3-8B can fall into a repetition loop on long list answers: the same line is
emitted over and over with only the list counter changing, until the token budget
runs out. Observed live on the maritime-deception question: items 16-74 identical
to item 15, ending in a bare "75." (cache entry ``bafba693``, 1800 tokens).

Normalisation strips the list counter, citation markers and punctuation, but keeps
content digits, so list items that differ only by a resolution number or a year
(2216 vs 2624) are never treated as duplicates.
"""

from __future__ import annotations

import re

#: Token-set Jaccard above this value counts a line as a repeat of an earlier one.
DUP_SIMILARITY = 0.8
#: Share of a line's tokens that must appear in one earlier line for it to count
#: as a repeat (this is what catches a line the token budget cut mid-word).
CONTAIN_SIMILARITY = 0.9
#: Shortest token that may match another by word prefix (``الم`` -> ``الملاحة``).
_MIN_PREFIX = 3

_CITE = re.compile(r"\[\d{1,3}\]")
_LEADING_NUM = re.compile(r"^\s*\d{1,3}[.)]\s+")


def _plain(line: str) -> str:
    """Citation markers and punctuation removed (no list-counter handling)."""
    x = _CITE.sub(" ", line or "")
    x = re.sub(r"\W+", " ", x, flags=re.UNICODE)
    return " ".join(x.split())


def normalize_line(line: str) -> str:
    """Comparison key for one line: no list counter, citation marker or punctuation."""
    x = _CITE.sub(" ", line or "")
    x = _LEADING_NUM.sub("", x)
    x = re.sub(r"\W+", " ", x, flags=re.UNICODE)
    return " ".join(x.split())


def line_tokens(line: str) -> set[str]:
    """Token set of the normalised line."""
    return set(normalize_line(line).split())


def is_bare_number(line: str) -> bool:
    """True for a line that is only a number, e.g. the stray ``75.`` of a loop.

    Checked before the list counter is stripped, so a lone counter line ("75. ")
    counts too.
    """
    key = _plain(line)
    return bool(key) and key.isdigit()


def _token_matches(t: str, u: str) -> bool:
    """Exact match, or one token is a word prefix of the other (cut mid-word)."""
    if t == u:
        return True
    if min(len(t), len(u)) < _MIN_PREFIX:
        return False
    return t.startswith(u) or u.startswith(t)


def _contained(a: set[str], b: set[str]) -> bool:
    """True when (almost) every token of the current line ``a`` appears in line ``b``.

    A line the token budget cut mid-word looks unlike any full line by token-set
    similarity alone (its partial last token matches nothing), but every token it
    does have is a prefix of the loop line's words.
    """
    if not a or not b or len(a) > len(b):
        return False
    hit = sum(1 for t in a if any(_token_matches(t, u) for u in b))
    return hit / len(a) >= CONTAIN_SIMILARITY


def _similar(a: set[str], b: set[str]) -> bool:
    """True when the current line ``a`` repeats the earlier line ``b``."""
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a & b) / len(a | b) > DUP_SIMILARITY:
        return True
    return _contained(a, b)


def is_repeat(line: str, seen: list[set[str]]) -> bool:
    """True when the line is a bare number or repeats any line already in ``seen``."""
    if is_bare_number(line):
        return True
    toks = line_tokens(line)
    if not toks:
        return False
    return any(_similar(toks, s) for s in seen)


def tail_repeats(text: str) -> bool:
    """True when the last non-empty line repeats an earlier line or is a bare number."""
    lines = [line for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return False
    seen = [line_tokens(line) for line in lines[:-1]]
    return is_repeat(lines[-1], seen)


def cut_repeated_tail(text: str) -> str:
    """Drop trailing lines that repeat earlier content or are bare numbers.

    Used when generation hit the token limit: a looped tail only burns budget, so
    the answer is cut at its last non-repeated line.
    """
    lines = (text or "").splitlines()
    seen: list[set[str]] = []
    last_good = -1
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if is_repeat(line, seen):
            continue
        toks = line_tokens(line)
        if toks:
            seen.append(toks)
        last_good = i
    return "\n".join(lines[: last_good + 1]).rstrip()
