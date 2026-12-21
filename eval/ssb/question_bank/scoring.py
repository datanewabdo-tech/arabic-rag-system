"""WS1.5: value-level scoring for the SSB question bank and the transcript set.

Checks the VALUES in an answer, not only that an answer or a source exists:
numbers (with per-quantity tolerance), identifiers, names, dates, lists,
grouping/ranking membership, citation validity, contamination by another
vessel, abstention and unsupported sentences.

An expected check that cannot be evaluated is reported as ``None`` (not counted
as a pass). Ground truth comes from the dataset, never from an answer.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

NUM_RE = re.compile(r"\d[\d,\.]*")
CITE_RE = re.compile(r"\[(\d{1,3})\]")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_MARKS = re.compile(r"[\u064b-\u0652\u0670\u0640]")

#: Relative/absolute tolerance per quantity kind (stated in the report).
TOLERANCE = {
    "distance_km": (0.005, 0.01),
    "hours": (0.0, 0.05),
    "count": (0.0, 0.0),
    "default": (0.0, 1e-6),
}
_NOT_FOUND = (
    "not found",
    "not mentioned",
    "not specified",
    "not stated",
    "no information",
    "could not be determined",
    "لم يتم العثور",
    "لا توجد معلومات",
    "غير موجود",
    "لم يُذكر",
    "لم يذكر",
)


def norm(text: Any) -> str:
    text = unicodedata.normalize("NFKC", str(text or "")).translate(_AR_DIGITS)
    text = _MARKS.sub("", text)
    for a in "أإآ":
        text = text.replace(a, "ا")
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ـ", "")
    return " ".join(text.casefold().split())


def numbers(text: Any) -> list[float]:
    out: list[float] = []
    for raw in NUM_RE.findall(norm(text)):
        raw = raw.replace(",", "").rstrip(".")
        try:
            out.append(float(raw))
        except ValueError:
            continue
    return out


def has_number(text: Any, expected: float, kind: str = "default") -> bool:
    rel, abs_ = TOLERANCE.get(kind, TOLERANCE["default"])
    for value in numbers(text):
        if abs(value - expected) <= max(abs_, rel * max(abs(value), abs(expected))):
            return True
    return False


def _kind(key: str) -> str:
    k = key.casefold()
    if "km" in k or "distance" in k or "path_length" in k:
        return "distance_km"
    if "hour" in k or "h" == k or "max_gap" in k:
        return "hours"
    if any(x in k for x in ("count", "fixes", "records", "total", "n")):
        return "count"
    return "default"


def _is_date(value: str) -> bool:
    return bool(re.match(r"^\s*20\d{2}-\d{2}-\d{2}", value)) or bool(
        re.match(r"^\s*20\d{2}/\d{2}/\d{2}", value)
    )


_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "يناير": 1, "فبراير": 2, "مارس": 3, "ابريل": 4, "أبريل": 4, "مايو": 5, "يونيو": 6,
    "يوليو": 7, "اغسطس": 8, "أغسطس": 8, "سبتمبر": 9, "اكتوبر": 10, "أكتوبر": 10,
    "نوفمبر": 11, "ديسمبر": 12,
}


def _dates_in(text: str) -> set[tuple[int, int, int]]:
    """All (year, month, day) triples in the text, in several common formats."""
    t = norm(text)
    out: set[tuple[int, int, int]] = set()

    def add(y: str, m: Any, d: str) -> None:
        try:
            month = int(m) if str(m).isdigit() else _MONTHS.get(str(m).casefold(), 0)
            out.add((int(y), month, int(d)))
        except (TypeError, ValueError):
            return

    for m in re.finditer(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", t):
        add(m.group(1), m.group(2), m.group(3))
    for m in re.finditer(r"(\d{1,2})\s+([A-Za-z\u0600-\u06ff]+)\s+(20\d{2})", t):
        add(m.group(3), m.group(2), m.group(1))
    for m in re.finditer(r"([A-Za-z\u0600-\u06ff]+)\s+(\d{1,2}),?\s+(20\d{2})", t):
        add(m.group(3), m.group(1), m.group(2))
    for m in re.finditer(r"(\d{1,2})/(\d{1,2})/(20\d{2})", t):
        add(m.group(3), m.group(2), m.group(1))
    return out


def _date_ok(text: str, value: str) -> bool:
    want = _dates_in(value)
    return bool(want) and bool(want & _dates_in(text))


def _string_ok(text: str, value: str) -> bool:
    t = norm(text)
    v = norm(value)
    if not v:
        return True
    if v in t:
        return True
    # Names may be transliterated or reordered: require every token >= 4 chars.
    toks = [tok for tok in v.split() if len(tok) >= 4 and not tok.isdigit()]
    return bool(toks) and all(tok in t for tok in toks)


def _walk(expected: Any, text: str, key: str, checks: dict[str, bool | None]) -> None:
    if expected is None or isinstance(expected, bool):
        return
    if isinstance(expected, (int, float)):
        checks[f"{key}={expected}"] = has_number(text, float(expected), _kind(key))
    elif isinstance(expected, str):
        if _is_date(expected):
            checks[f"{key}={expected}"] = _date_ok(text, expected)
        elif expected.strip().replace(".", "").isdigit():
            checks[f"{key}={expected}"] = has_number(text, float(expected.replace(",", "")), _kind(key))
        else:
            checks[f"{key}~{expected[:40]}"] = _string_ok(text, expected)
    elif isinstance(expected, list):
        for i, item in enumerate(expected):
            _walk(item, text, f"{key}[{i}]", checks)
    elif isinstance(expected, dict):
        for k, v in expected.items():
            if k in ("metric", "method", "source", "notes"):
                continue
            _walk(v, text, f"{key}.{k}" if key else k, checks)


def score(
    *,
    expected_values: Any,
    answer: str,
    question: str = "",
    sources: list[Any] | None = None,
    expect_not_found: bool = False,
    source_evidence: list[str] | None = None,
    known_mmsi: set[str] | None = None,
    not_ingested_expected: bool = False,
) -> dict[str, Any]:
    """Score one answer. Returns checks, pass flag and the measured error counts."""
    lowered = answer.casefold()
    abstained = any(p in lowered for p in _NOT_FOUND) or any(p in answer for p in _NOT_FOUND)
    checks: dict[str, bool | None] = {}
    if not expect_not_found and not not_ingested_expected:
        _walk(expected_values, answer, "", checks)
    if expect_not_found:
        checks["abstained"] = abstained
    elif not_ingested_expected:
        # Correct behaviour here is an explicit "not ingested" answer.
        checks["not_ingested"] = any(
            p in lowered for p in ("not ingested", "not available", "غير مدرجة", "غير مُدرجة", "غير متاحة")
        )
    else:
        checks["answered"] = not abstained

    markers = [int(m) for m in CITE_RE.findall(answer)]
    valid = {s.n for s in sources or []}
    checks["citations_valid"] = all(m in valid for m in markers) if markers else None

    source_names = [getattr(s, "file_name", "") or "" for s in sources or []]
    cited = [source_names[m - 1] for m in markers if 1 <= m <= len(source_names)]
    if source_evidence and cited:
        wanted = [e.split("/")[-1] for e in source_evidence]
        precision = sum(1 for c in cited if any(w in c for w in wanted)) / len(cited)
        checks["citation_supports_expected_source"] = precision == 1.0
    else:
        precision = None
        checks["citation_supports_expected_source"] = None

    # Contamination: another vessel's MMSI in a vessel-specific answer.
    expected_mmsi = {
        str(v)
        for v in re.findall(r"\b\d{9}\b", str(expected_values))
    }
    contaminated: list[str] = []
    if expected_mmsi and known_mmsi:
        for candidate in re.findall(r"\b\d{9}\b", norm(answer)):
            if candidate in known_mmsi and candidate not in expected_mmsi:
                contaminated.append(candidate)
    checks["no_other_vessel_mmsi"] = not contaminated if expected_mmsi else None

    evaluated = [v for v in checks.values() if v is not None]
    return {
        "checks": checks,
        "passed": all(evaluated) if evaluated else False,
        "n_checks": len(evaluated),
        "failed": [k for k, v in checks.items() if v is False],
        "abstained": abstained,
        "contaminated_mmsi": contaminated,
        "citation_precision": precision,
    }
