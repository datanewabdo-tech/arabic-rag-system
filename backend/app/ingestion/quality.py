"""Format-agnostic extraction quality checks (CLAUDE.md §5.1 step 5) and Arabic repairs.

Signals per unit text:
  * plausibility    - share of characters that belong to normal Arabic/Latin text
  * letter share    - Arabic/Latin letters among non-space characters
  * presentation    - share of letters that are presentation-form glyphs (U+FB50-U+FEFF)
  * reversed        - share of Arabic words that look reversed (start with ة/ى/a mark;
                      'reversed tanween' words like امويً) - observed with pdfium (D-016)
  * mojibake        - UTF-8 Arabic decoded as Windows-1252 ("Ø§Ù„..."), U+FFFD
  * valid words     - share of word tokens that are single-script and of plausible length
  * density         - characters per page area / image coverage (PDF pages)
The score is 1.0 for clean text and drops multiplicatively with each problem.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.ingestion.plausibility import letter_share, text_plausibility

_AR_WORD = re.compile("[\u0621-\u064a\u064b-\u065f\u0670\u0640]+")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_LAT_CHAR = re.compile("[A-Za-z]")
_CYR_CHAR = re.compile("[\u0400-\u04ff]")
_CODE_SPAN = re.compile(r"`[^`]*`")
_PRESENTATION = re.compile("[\ufb50-\ufdff\ufe70-\ufefe]")
_MOJIBAKE = re.compile(
    "[\u00d8\u00d9][\u0080-\u00bf\u2018-\u203a\u0152-\u0192]|\u00c3[\u0080-\u00bf]|\ufffd"
)
_MARKS = "\u064b-\u065f\u0670"
_REVERSED_START = re.compile(f"^[\u0629\u0649{_MARKS}\u0640]")
_REVERSED_TANWEEN = re.compile(
    f"^\u0627[\u0621-\u064a{_MARKS}]*[\u0621-\u0626\u0628-\u0628\u062a-\u064a]\u064b$"
)
_CLUSTER = re.compile(f".[{_MARKS}]*", re.DOTALL)
_AR_CHAR = re.compile("[\u0600-\u06ff]")
# Definite-article signals (calibrated on every ingested unit, eval/reports/
# quality_damage_check_*.md): real Arabic prose has >= 13 % of words starting with "ال"
# (min over units with >= 20 Arabic words) and practically no words ending in the
# reversed article "لا". Fully reversed text inverts this; random letters have neither.
_ARTICLE_MIN_WORDS = 15  # real min share 13.3 % already at 14 words
_ARTICLE_MIN_SHARE = 0.03
_REVERSED_ARTICLE_MIN = 8  # article-like words needed before the ratio is trusted
_REVERSED_ARTICLE_MAX = 0.3
# Symbols inside words: real units peak at 6.7 % (a receipt's "×"); random noise ~65 %.
_NOISY_TOKEN_MAX = 0.2
_NOISY_MIN_TOKENS = 8
_IN_WORD_OK = set("-.,/:_@'\u2019%+&()")

# Corrupted Arabic text-layer signals: some PDF extractors return Arabic as dotless/rasm
# glyphs or as isolated/split letters. These look like valid Arabic to the lexical scorer
# (valid_words stays high) so they pass min_score and block OCR fallback. Opt-in guard.
_DOTLESS_AR = set("\u066e\u066f\u06ba\u06a1")
_PERSIAN_AR = set("\u06cc\u06a9\u06af\u067e\u0686\u0698\u06d2\u06c1")


@dataclass
class Quality:
    """Quality assessment of one candidate text."""

    score: float
    ok: bool
    signals: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def detect_corrupted_arabic(
    text,
    *,
    min_arabic_chars=80,
    max_dotless_pct=2.0,
    max_persian_pct=2.0,
    max_single_token_pct=30.0,
    max_short_token_pct=45.0,
    max_tokens_per_100_chars=28.0,
):
    # Detect Arabic text that is likely a corrupted PDF text layer.
    # Returns (flagged, signals, reasons). Flagged only when enough Arabic exists and a
    # corruption signal crosses its threshold.
    ar_tokens = _AR_WORD.findall(text)
    chars = "".join(ar_tokens)
    n = len(chars)
    all_ar = [
        c
        for c in text
        if "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f" or "\u08a0" <= c <= "\u08ff"
    ]
    signals = {
        "arabic_chars": n,
        "arabic_tokens": len(ar_tokens),
        "arabic_script_chars": len(all_ar),
    }
    if len(all_ar) < min_arabic_chars and n < min_arabic_chars:
        signals["corrupted_arabic"] = False
        return False, signals, []
    denom = max(len(all_ar), n, 1)
    dotless = sum(1 for c in all_ar if c in _DOTLESS_AR)
    persian = sum(1 for c in all_ar if c in _PERSIAN_AR)
    dotless_pct = dotless / denom * 100
    persian_pct = persian / denom * 100
    reasons = []
    if dotless_pct > max_dotless_pct:
        reasons.append("dotless/rasm Arabic glyphs (corrupted text layer)")
    if persian_pct > max_persian_pct:
        reasons.append("Persian/Urdu letter forms in Arabic text (corrupted mapping)")
    # Arabic-script chars present but few valid Arabic word tokens => corrupted glyph mapping.
    if len(all_ar) >= min_arabic_chars and n < max(20, min_arabic_chars / 2):
        reasons.append("Arabic-script chars without valid Arabic words (corrupted text layer)")
        signals.update(
            {
                "dotless_ar_pct": round(dotless_pct, 3),
                "persian_ar_pct": round(persian_pct, 3),
                "single_ar_token_pct": 0.0,
                "short_ar_token_pct": 0.0,
                "ar_tokens_per_100_chars": 0.0,
                "corrupted_arabic": True,
            }
        )
        return True, signals, reasons
    if not ar_tokens:
        signals["corrupted_arabic"] = False
        return False, signals, []
    single = sum(1 for tok in ar_tokens if len(tok) == 1)
    short = sum(1 for tok in ar_tokens if len(tok) <= 2)
    token_count = len(ar_tokens)
    single_pct = single / token_count * 100
    short_pct = short / token_count * 100
    tpc = token_count / (n / 100)
    signals.update(
        {
            "dotless_ar_pct": round(dotless_pct, 3),
            "persian_ar_pct": round(persian_pct, 3),
            "single_ar_token_pct": round(single_pct, 3),
            "short_ar_token_pct": round(short_pct, 3),
            "ar_tokens_per_100_chars": round(tpc, 3),
        }
    )
    bad_rev, ar_words = reversed_words(text)
    rev_pct = bad_rev / ar_words * 100 if ar_words else 0.0
    signals["reversed_words_pct"] = round(rev_pct, 3)
    # Same 3% threshold the quality score uses for its "reversed Arabic words" reason:
    # a reversed text layer is corruption even when the individual tokens look valid.
    if ar_words >= 20 and rev_pct > 3.0:
        reasons.append("reversed Arabic words (corrupted text layer)")
    if (
        single_pct > max_single_token_pct
        and short_pct > max_short_token_pct
        and tpc > max_tokens_per_100_chars
    ):
        reasons.append("split/isolated Arabic letters (corrupted text layer)")
    flagged = bool(reasons)
    signals["corrupted_arabic"] = flagged
    return flagged, signals, reasons


def reversed_words(text: str) -> tuple[int, int]:
    """(suspicious reversed Arabic words, Arabic words)."""
    words = _AR_WORD.findall(text)
    bad = sum(1 for w in words if _REVERSED_START.match(w) or _REVERSED_TANWEEN.match(w))
    return bad, len(words)


def article_signals(text: str) -> tuple[float, float, int]:
    """(share of Arabic words starting with "ال", reversed-article ratio, Arabic words).

    The ratio is words ending in "لا" / (those + words starting with "ال").
    """
    words = [w for w in _AR_WORD.findall(text) if len(w) >= 2]
    al = sum(1 for w in words if w.startswith("\u0627\u0644"))
    la = sum(1 for w in words if len(w) > 3 and w.endswith("\u0644\u0627"))
    share = al / len(words) if words else 0.0
    ratio = la / (al + la) if al + la >= _REVERSED_ARTICLE_MIN else 0.0
    return share, ratio, len(words)


def _single_script(word: str) -> bool:
    """A word written in exactly one supported script (mixed or unknown is invalid)."""
    return sum(bool(p.search(word)) for p in (_AR_CHAR, _LAT_CHAR, _CYR_CHAR)) == 1


def _arabic_prose(text: str) -> bool:
    """Predominantly Arabic-script letters, and not Persian/Urdu orthography.

    The definite-article calibration only applies to Arabic prose; Persian uses
    the same script without "ال" as an article, so it must not be judged by it.
    """
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    arabic = sum(
        1
        for c in letters
        if "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f" or "\u08a0" <= c <= "\u08ff"
    )
    return arabic / len(letters) >= 0.5 and not any(c in _PERSIAN_AR for c in text)


def noisy_token_share(text: str) -> tuple[float, int]:
    """(share of tokens with symbols inside them, tokens). Edge punctuation is ignored.

    Markdown inline code (``documents.jsonl``, ``gps-event``) is deliberately
    symbolic and is not a sign of broken font mapping, so code spans are skipped.
    """
    tokens = bad = 0
    for tok in _CODE_SPAN.sub(" ", text).split():
        core = tok.strip("".join(c for c in tok if unicodedata.category(c)[0] == "P"))
        if not core:
            continue
        tokens += 1
        if any(unicodedata.category(c)[0] in "PS" and c not in _IN_WORD_OK for c in core):
            bad += 1
    return (bad / tokens if tokens else 0.0), tokens


def assess(
    text: str,
    *,
    min_chars: int = 1,
    min_score: float = 0.75,
    page_area_pt2: float | None = None,
    image_coverage: float | None = None,
    min_chars_per_page: int = 30,
) -> Quality:
    """Score a candidate text for one unit."""
    stripped = "".join(text.split())
    chars = len(stripped)
    reasons: list[str] = []
    if chars < min_chars:
        return Quality(0.0, False, {"chars": chars}, ["no text"])
    plaus = text_plausibility(text)
    letters = letter_share(text)
    letter_count = sum(1 for c in stripped if c.isalpha()) or 1
    pres = len(_PRESENTATION.findall(text)) / letter_count
    bad_rev, ar_words = reversed_words(text)
    rev = bad_rev / ar_words if ar_words else 0.0
    moj = len(_MOJIBAKE.findall(text)) / max(chars, 1)
    words = _WORD.findall(text)
    valid = (
        sum(1 for w in words if 1 <= len(w) <= 25 and _single_script(w)) / len(words)
        if words
        else 0.0
    )
    art_share, art_rev, art_words = article_signals(text)
    # The article heuristic was calibrated on Arabic prose; it must not judge a
    # Persian/Urdu text (Arabic script, different article) or a non-Arabic text.
    no_articles = (
        _arabic_prose(text) and art_words >= _ARTICLE_MIN_WORDS and art_share < _ARTICLE_MIN_SHARE
    )
    noisy, n_tokens = noisy_token_share(text)
    is_noisy = n_tokens >= _NOISY_MIN_TOKENS and noisy > _NOISY_TOKEN_MAX
    score = plaus
    if is_noisy:
        score *= max(0.0, 1 - 2 * noisy)
    if art_rev > _REVERSED_ARTICLE_MAX:
        score *= max(0.0, 1 - art_rev)
    if no_articles:
        score *= 0.5
    score *= max(0.0, 1 - 2 * pres)
    score *= max(0.0, 1 - 3 * rev)
    score *= max(0.0, 1 - 20 * moj)
    if words:
        score *= 0.5 + 0.5 * valid
    if letters < 0.15:
        score *= 0.8  # mostly numbers/symbols: possible for tables, suspicious for prose
    signals = {
        "chars": chars,
        "plausibility": round(plaus, 3),
        "letter_share": round(letters, 3),
        "presentation_forms": round(pres, 3),
        "reversed_words": round(rev, 3),
        "mojibake": round(moj, 4),
        "valid_words": round(valid, 3),
        "article_share": round(art_share, 3),
        "reversed_article": round(art_rev, 3),
        "noisy_tokens": round(noisy, 3),
    }
    if page_area_pt2:
        density = chars / (page_area_pt2 / 1000)
        signals["chars_per_1000pt2"] = round(density, 2)
        if chars < min_chars_per_page:
            score *= 0.5
            reasons.append("very little text on page")
    if image_coverage is not None:
        signals["image_coverage"] = round(image_coverage, 3)
    if pres > 0.05:
        reasons.append("presentation-form glyphs")
    if rev > 0.03:
        reasons.append("reversed Arabic words")
    if is_noisy:
        reasons.append("symbols inside words (random characters / broken font mapping)")
    if art_rev > _REVERSED_ARTICLE_MAX:
        reasons.append("reversed Arabic text (definite article at word end)")
    if no_articles:
        reasons.append("no Arabic definite articles (gibberish or wrong encoding)")
    if moj > 0.002:
        reasons.append("mojibake / replacement characters")
    if plaus < 0.9:
        reasons.append("implausible characters")
    score = round(max(0.0, min(1.0, score)), 4)
    return Quality(score, score >= min_score, signals, reasons)


# ----------------------------------------------------------------------------- repairs
_PERCENT_BEFORE = re.compile(r"(?<![\w%])%(\d[\d.,]*)")
_AR_COMMA_BEFORE_NUM = re.compile(r"\u060c(\d[\d,.]*)")
_CODE_FLIPPED = re.compile(r"(?<![\w-])-((?:\d+-)*\d+)([A-Z]{1,6})(?![\w-])")
# pdfium splits a word ending in tanween-alef ("بدءاً") into lone alef, the reversed stem
# and a lone fathatan: "ا ءدب ً". A lone alef or a lone combining mark is never a word.
_SPLIT_TANWEEN = re.compile("(?<!\\S)\u0627 ([\u0621-\u064a]+) \u064b(?!\\S)")
# A sentence-final full stop placed before the number in RTL lines: "عام .2027".
_PERIOD_BEFORE_NUM = re.compile(r"(?<!\S)\.(\d[\d,]*)(?=[ \t]*$)", re.MULTILINE)
# Brackets pdfium cannot place in RTL runs come out as isolated tokens: ") ( ) ... ( ...".
# Removed only on lines whose bracket sequence is malformed ("( أ ) مع ( ب )" is kept).
_STRAY_BRACKET = re.compile(r"(?<!\S)[()](?!\S)[ \t]*")


def _brackets_well_formed(line: str) -> bool:
    depth = 0
    for ch in line:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _drop_stray_brackets(text: str) -> tuple[str, int]:
    total = 0
    lines = []
    for line in text.split("\n"):
        if not _brackets_well_formed(line):
            line, n = _STRAY_BRACKET.subn("", line)
            total += n
        lines.append(line)
    return "\n".join(lines), total


def _fix_reversed_word(word: str) -> str:
    if not (_REVERSED_TANWEEN.match(word) or _REVERSED_START.match(word)):
        return word
    if _REVERSED_TANWEEN.match(word):
        base = word[:-1]
        clusters = _CLUSTER.findall(base)
        return "".join(reversed(clusters)) + "\u064b"
    clusters = _CLUSTER.findall(word)
    return "".join(reversed(clusters))


# Word repairs fix sporadic pdfium defects (real pages: at most 4.3 % of Arabic words
# flagged as reversed). Above this share the reversal is systemic: repairing only the
# marker words would leave the rest reversed, so the repair must not be trusted.
REPAIR_MAX_REVERSED_SHARE = 0.10


def repair_trustworthy(text: str) -> bool:
    """False when too many words look reversed for word-level repair to be safe."""
    bad, words = reversed_words(text)
    return not (words >= 5 and bad / words > REPAIR_MAX_REVERSED_SHARE)


def repair_arabic(text: str, *, pdf: bool = True) -> tuple[str, dict[str, int]]:
    """Repair known PDF text-layer defects. Returns (text, counts per repair).

    ``pdf=False`` (Office/text formats) applies only the word-level repairs; the
    bracket/period/split-word rules describe pdfium's RTL layout defects and are never
    applied to text that did not come from a PDF text layer.
    """
    counts = {
        "reversed_words": 0,
        "split_tanween": 0,
        "percent": 0,
        "arabic_comma": 0,
        "codes": 0,
        "period_before_number": 0,
        "stray_brackets": 0,
    }

    def word_sub(m: re.Match[str]) -> str:
        fixed = _fix_reversed_word(m.group(0))
        if fixed != m.group(0):
            counts["reversed_words"] += 1
        return fixed

    if _AR_CHAR.search(text):
        if pdf:
            text, counts["split_tanween"] = _SPLIT_TANWEEN.subn(
                lambda m: "".join(reversed(_CLUSTER.findall(m.group(1)))) + "\u0627\u064b",
                text,
            )
        text = _AR_WORD.sub(word_sub, text)
        text, counts["percent"] = _PERCENT_BEFORE.subn(r"\1%", text)
        text, counts["arabic_comma"] = _AR_COMMA_BEFORE_NUM.subn("\\1\u060c", text)
        text, counts["codes"] = _CODE_FLIPPED.subn(r"\2-\1", text)
        if pdf:
            text, counts["period_before_number"] = _PERIOD_BEFORE_NUM.subn(r"\1.", text)
            text, counts["stray_brackets"] = _drop_stray_brackets(text)
    return text, counts


def repair_payload(
    blocks: list[dict[str, Any]], *, pdf: bool = True
) -> tuple[list[dict[str, Any]], int]:
    """Apply :func:`repair_arabic` to block texts and table cells; returns (blocks, changes)."""
    total = 0
    out = []
    for b in blocks:
        b = dict(b)
        if b.get("text"):
            b["text"], c = repair_arabic(b["text"], pdf=pdf)
            total += sum(c.values())
        if b.get("rows"):
            new_rows = []
            for row in b["rows"]:
                new_row = []
                for cell in row:
                    fixed, c = repair_arabic(cell, pdf=pdf)
                    total += sum(c.values())
                    new_row.append(fixed)
                new_rows.append(new_row)
            b["rows"] = new_rows
        out.append(b)
    return out, total
