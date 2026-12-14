"""Deterministic arithmetic over table rows stored as text chunks.

CSV/XLSX ingestion keeps the extracted rows as text chunks even when the DuckDB
table store is unavailable, in a regular ``Key: value | Key: value`` form, one row
after another (a row restarts when a key repeats). These functions rebuild the
rows and answer count/min/max/sum/compare/above-X questions exactly, naming the
rows they used. Plain Python: no new dependency.

Limitations: a cell value containing ``|`` or ``:`` cannot be told apart from the
pair separators; rows are identified by their first value (Month, row index, ...).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_PAIR = re.compile(r"\s*([^:|]+?)\s*:\s*([^|]*)")
_WORD = re.compile(r"\w+", re.UNICODE)

#: Arabic month names -> English abbreviation used in the stored rows.
_MONTHS = {
    "يناير": "jan", "فبراير": "feb", "مارس": "mar", "أبريل": "apr",
    "ابريل": "apr", "إبريل": "apr", "مايو": "may", "يونيو": "jun",
    "يوليو": "jul", "أغسطس": "aug", "اغسطس": "aug", "سبتمبر": "sep",
    "أكتوبر": "oct", "اكتوبر": "oct", "نوفمبر": "nov", "ديسمبر": "dec",
}

_ABOVE = re.compile(
    r"(?:above|over|greater than|more than|أعلى من|أكبر من|أكثر من|يزيد عن|تزيد عن|فوق)"
    r"\s*[=:]?\s*(\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
_BELOW = re.compile(
    r"(?:below|under|less than|أقل من|أدنى من|تحت)\s*[=:]?\s*(\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
_MIN = re.compile(r"\b(?:lowest|minimum|min|least|smallest)\b|أدنى|الحد الأدنى|أقل قيمة|الأقل|أصغر", re.IGNORECASE)
_MAX = re.compile(r"\b(?:highest|maximum|max|largest|greatest)\b|أعلى قيمة|الحد الأعلى|الأكبر|أكبر قيمة", re.IGNORECASE)
_SUM = re.compile(r"\b(?:total|sum|add up)\b|المجموع|الإجمالي|مجموع|إجمالي", re.IGNORECASE)
_COMPARE = re.compile(r"\b(?:compare|difference)\b|قارن|مقارنة|الفرق", re.IGNORECASE)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").casefold()).strip()


def to_number(value: str) -> float | None:
    """Cell value as a number (Arabic-Indic digits and thousands separators accepted)."""
    v = (value or "").translate(_AR_DIGITS).replace(",", "").replace("٬", "").strip()
    return float(v) if re.fullmatch(r"-?\d+(?:\.\d+)?", v) else None


def parse_rows(text: str) -> list[dict[str, str]]:
    """Rows of one chunk: a repeated key starts a new row."""
    rows: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for key, value in _PAIR.findall((text or "").replace("\n", " | ")):
        key, value = key.strip().strip('"'), value.strip()
        if not key:
            continue
        if key in cur:
            rows.append(cur)
            cur = {}
        cur[key] = value
    if cur:
        rows.append(cur)
    return rows


def merge_rows(texts: Iterable[str]) -> list[dict[str, str]]:
    """Rows from several chunks of the same table, duplicates removed.

    A row cut at a chunk boundary reappears complete in the next chunk, so the
    longer copy wins.
    """
    seen: dict[str, dict[str, str]] = {}
    order: list[str] = []
    for text in texts:
        for row in parse_rows(text):
            key = next(iter(row.values()), "") if row else ""
            if key in seen:
                if len(row) > len(seen[key]):
                    seen[key] = row
                continue
            seen[key] = row
            order.append(key)
    return [seen[k] for k in order]


def label(row: dict[str, str]) -> str:
    """Human name of a row: its first non-numeric value."""
    for value in row.values():
        if value and to_number(value) is None:
            return value
    return next(iter(row.values()), "")


def _numeric_columns(rows: list[dict[str, str]]) -> list[str]:
    cols: list[str] = []
    for col in rows[0]:
        if any(to_number(r.get(col, "")) is not None for r in rows):
            cols.append(col)
    return cols


def find_column(rows: list[dict[str, str]], question: str) -> str | None:
    """The numeric column whose name appears in the question (longest match)."""
    if not rows:
        return None
    q = _norm(question)
    hits = [c for c in _numeric_columns(rows) if _norm(c).strip('"') and _norm(c).strip('"') in q]
    if hits:
        return max(hits, key=len)
    cols = _numeric_columns(rows)
    return cols[0] if len(cols) == 1 else None


def find_row(rows: list[dict[str, str]], question: str) -> dict[str, str] | None:
    """The row whose label is named in the question (exact, alias or word prefix)."""
    q = _norm(question)
    words = _WORD.findall(q)
    best: tuple[int, dict[str, str]] | None = None
    for row in rows:
        for value in row.values():
            nv = _norm(value)
            if not nv or to_number(value) is not None:
                continue
            # the stored row may use the English month abbreviation while the
            # question uses the Arabic name (or the reverse)
            aliases = {nv} | {ar for ar, en in _MONTHS.items() if en == nv}
            if nv in _MONTHS:
                aliases.add(_MONTHS[nv])
            score = 0
            if any(a in q for a in aliases):
                score = len(nv)
            elif len(nv) >= 3 and any(w.startswith(a) for a in aliases for w in words):
                score = len(nv)
            if score and (best is None or score > best[0]):
                best = (score, row)
    return best[1] if best else None


def _threshold(match: re.Match[str]) -> float:
    return float(match.group(1).translate(_AR_DIGITS).replace(",", ""))


def compute(question: str, rows: list[dict[str, str]]) -> dict | None:
    """Recognise and evaluate a table question; ``None`` when it is not one."""
    if len(rows) < 2:
        return None
    col = find_column(rows, question)

    m = _ABOVE.search(question)
    if m and col:
        thr = _threshold(m)
        hits = [
            (label(r), v)
            for r in rows
            if (v := to_number(r.get(col, ""))) is not None and v > thr
        ]
        return {"op": "above", "column": col, "threshold": thr, "rows": hits, "count": len(hits)}

    m = _BELOW.search(question)
    if m and col:
        thr = _threshold(m)
        hits = [
            (label(r), v)
            for r in rows
            if (v := to_number(r.get(col, ""))) is not None and v < thr
        ]
        return {"op": "below", "column": col, "threshold": thr, "rows": hits, "count": len(hits)}

    for op, pattern in (("min", _MIN), ("max", _MAX)):
        if pattern.search(question):
            if not col:
                return None
            vals = [(label(r), v) for r in rows if (v := to_number(r.get(col, ""))) is not None]
            if not vals:
                return None
            lbl, val = (min if op == "min" else max)(vals, key=lambda x: x[1])
            return {"op": op, "column": col, "label": lbl, "value": val}

    if _SUM.search(question):
        if not col:
            return None
        vals = [v for r in rows if (v := to_number(r.get(col, ""))) is not None]
        return {"op": "sum", "column": col, "value": sum(vals), "count": len(vals)}

    if _COMPARE.search(question):
        if not col:
            return None
        first = find_row(rows, question)
        if first is not None:
            rest = [r for r in rows if r is not first]
            second_row = None
            q = _norm(question)
            for r in rest:
                lbl = _norm(label(r))
                if lbl and lbl in q.replace(_norm(label(first)), "", 1):
                    second_row = r
                    break
            if second_row is not None:
                v1, v2 = to_number(first.get(col, "")), to_number(second_row.get(col, ""))
                if v1 is not None and v2 is not None:
                    hi = label(first) if v1 >= v2 else label(second_row)
                    return {
                        "op": "compare", "column": col,
                        "a": (label(first), v1), "b": (label(second_row), v2), "highest": hi,
                    }
        return None

    row = find_row(rows, question)
    if row is not None and col:
        value = to_number(row.get(col, ""))
        if value is not None:
            return {"op": "lookup", "column": col, "label": label(row), "value": value}
    return None


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def render(result: dict, lang: str) -> str:
    """One-sentence answer in the question language, naming the rows used."""
    col = result["column"]
    op = result["op"]
    ar = lang == "ar"
    if op in ("above", "below"):
        sep = "، " if ar else ", "
        names = sep.join(f"{lbl} ({_fmt(v)})" for lbl, v in result["rows"]) or ("لا يوجد" if ar else "none")
        if ar:
            word = "أعلى" if op == "above" else "أقل"
            return f"عدد الصفوف التي قيمة {col} فيها {word} من {_fmt(result['threshold'])} هو {result['count']}: {names}."
        word = "above" if op == "above" else "below"
        return f"There are {result['count']} rows with {col} {word} {_fmt(result['threshold'])}: {names}."
    if op in ("min", "max"):
        if ar:
            word = "أدنى" if op == "min" else "أعلى"
            return f"{word} قيمة في عمود {col} هي {_fmt(result['value'])} (الصف {result['label']})."
        word = "lowest" if op == "min" else "highest"
        return f"The {word} {col} value is {_fmt(result['value'])}, in {result['label']}."
    if op == "sum":
        if ar:
            return f"مجموع عمود {col} هو {_fmt(result['value'])} ({result['count']} صفوف)."
        return f"The total of the {col} column is {_fmt(result['value'])} ({result['count']} rows)."
    if op == "compare":
        (la, va), (lb, vb) = result["a"], result["b"]
        if ar:
            return f"مقارنة عمود {col}: {la}={_fmt(va)}، {lb}={_fmt(vb)}؛ الأعلى {result['highest']}."
        return f"{col} compared: {la}={_fmt(va)}, {lb}={_fmt(vb)}; highest: {result['highest']}."
    if op == "lookup":
        if ar:
            return f"قيمة {col} للصف {result['label']} هي {_fmt(result['value'])}."
        return f"The {col} value for {result['label']} is {_fmt(result['value'])}."
    return ""
