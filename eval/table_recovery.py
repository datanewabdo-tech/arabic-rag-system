"""Position-aware table recovery experiment (read-only, on a copy of the PDF).

Rebuilds tables from the PDF's word rectangles instead of from Docling's
markdown: words -> y-bands (rows) -> x-clusters (columns) -> grid -> merged
multi-row headers. For each target page it compares the reconstructed grid with
the stored markdown table and renders the page image for visual verification.

    python eval/table_recovery.py --pdf /tmp/egyea-copy.pdf --version <uuid> --out /tmp/recovery

Nothing is written to the database, Qdrant or the stored document.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import Unit
from app.db.session import get_engine
from app.tables.extract import parse_number

TARGETS = [34, *range(50, 62), 65]
Y_TOL = 4.0  # points: words on one visual line
X_GAP = 14.0  # points: minimum gap between two column starts


def _words(page: Any) -> list[tuple[str, float, float, float, float]]:
    """(text, left, y_top, right, y_bottom) for every word rectangle."""
    tp = page.get_textpage()
    height = page.get_height()
    out = []
    for i in range(tp.count_rects()):
        left, bottom, right, top = tp.get_rect(i)
        txt = tp.get_text_bounded(left=left, bottom=bottom, right=right, top=top)
        txt = " ".join((txt or "").split())
        if txt:
            out.append((txt, left, height - top, right, height - bottom))
    return out


def _bands(words: list[tuple[str, float, float, float, float]]) -> list[list[tuple[str, float, float]]]:
    """Group words into visual lines (y-bands), each sorted left to right."""
    words = sorted(words, key=lambda w: (w[2], w[1]))
    lines: list[list[tuple[str, float, float]]] = []
    for txt, left, y, right, _b in words:
        if lines and abs(lines[-1][0][2] - y) <= Y_TOL:
            lines[-1].append((txt, left, right))
        else:
            lines.append([(txt, left, right)])
    for line in lines:
        line.sort(key=lambda w: w[1])
    return lines


def _cluster(xs: list[float]) -> list[float]:
    """Column centres: sorted x starts split where the gap exceeds X_GAP."""
    vals = sorted(xs)
    groups: list[list[float]] = [[vals[0]]]
    for v in vals[1:]:
        if v - groups[-1][-1] > X_GAP:
            groups.append([v])
        else:
            groups[-1].append(v)
    return [sum(g) / len(g) for g in groups]


def _column_bands(lines: list[list[tuple[str, float, float]]]) -> list[tuple[float, float]]:
    """Projection profile: x-ranges covered by words in most table lines.

    Numeric columns are right-aligned, so clustering word starts fails; a band
    that most rows cover works for both left-aligned labels and right-aligned
    numbers.
    """
    maxx = int(max(r for ln in lines for _, _, r in ln)) + 1
    cover = [0] * (maxx + 2)
    for ln in lines:
        for _w, left, right in ln:
            for x in range(int(left), min(int(right) + 1, maxx + 1)):
                cover[x] += 1
    thr = max(2, int(0.3 * len(lines)))
    bands: list[tuple[int, int]] = []
    start = None
    for x, c in enumerate(cover):
        if c >= thr and start is None:
            start = x
        elif c < thr and start is not None:
            if x - start >= 6:
                bands.append((start, x))
            start = None
    if start is not None and maxx - start >= 6:
        bands.append((start, maxx))
    return [(float(a), float(b)) for a, b in bands]


def _assign(left: float, right: float, bands: list[tuple[float, float]]) -> int:
    best, best_overlap = 0, -1.0
    for j, (a, b) in enumerate(bands):
        overlap = min(right, b) - max(left, a)
        if overlap > best_overlap:
            best, best_overlap = j, overlap
    return best


def reconstruct(page: Any) -> list[dict[str, Any]]:
    """Reconstructed table blocks (header merged over multi-row headers)."""
    lines = _bands(_words(page))
    table_lines = [
        ln
        for ln in lines
        if len(ln) >= 2 and any(re.search(r"\d", w) for w, _, _ in ln)
    ]
    if not table_lines:
        return []
    bands = _column_bands(table_lines)
    if len(bands) < 2:
        return []
    blocks: list[list[list[str]]] = []
    cur: list[list[str]] = []
    prev_y = None
    for ln in lines:
        if ln not in table_lines:
            continue
        y = ln[0][2]
        if prev_y is not None and y - prev_y > 3 * 14 and cur:
            blocks.append(cur)
            cur = []
        grid = [""] * len(bands)
        for w, left, right in ln:
            j = _assign(left, right, bands)
            grid[j] = (grid[j] + " " + w).strip()
        cur.append(grid)
        prev_y = ln[0][2]
    if cur:
        blocks.append(cur)
    out = []
    for b in blocks:
        if len(b) < 3:
            continue
        n_head = 0
        while n_head < min(5, len(b) - 1) and sum(
            1 for c in b[n_head] if parse_number(c) is not None
        ) < 2:
            n_head += 1
        header = [
            " / ".join(dict.fromkeys(b[k][j] for k in range(n_head) if b[k][j])) or f"column_{j + 1}"
            for j in range(len(bands))
        ]
        out.append(
            {
                "header": header,
                "rows": b[n_head:],
                "header_rows": n_head,
                "n_rows": len(b) - n_head,
                "n_cols": len(bands),
            }
        )
    return out


def stored_table(session: Any, version_id: str, page: int) -> list[list[str]]:
    """The stored markdown table of one page (first pipe table), as rows."""
    md = session.scalar(select(Unit.markdown).where(Unit.version_id == version_id, Unit.page == page))
    rows = []
    for line in (md or "").splitlines():
        if line.count("|") >= 2 and not re.match(r"^\s*\|[-: |]+\|\s*$", line):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", default="/tmp/recovery")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    factory = sessionmaker(bind=get_engine(Settings()))
    doc = pdfium.PdfDocument(args.pdf)
    report: list[dict[str, Any]] = []
    with factory() as s:
        for pno in TARGETS:
            page = doc[pno - 1]
            blocks = reconstruct(page)
            old = stored_table(s, args.version, pno)
            old_header = old[0] if old else []
            nb = blocks[0] if blocks else {}
            report.append(
                {
                    "page": pno,
                    "old_header": old_header[:12],
                    "old_rows": max(len(old) - 1, 0),
                    "old_cols": len(old_header),
                    "new_header": (nb.get("header") or [])[:12],
                    "new_rows": nb.get("rows"),
                    "new_cols": nb.get("cols"),
                    "new_header_rows": nb.get("header_rows"),
                    "new_sample": (nb.get("rows") or [])[:5],
                }
            )
            page.render(scale=2.0).to_pil().save(out / f"page_{pno}.png")
    (out / "recovery.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for e in report:
        print(
            f"page {e['page']}: old cols={e['old_cols']} rows={e['old_rows']} | "
            f"new cols={e['new_cols']} rows={e['new_rows']} header_rows={e['new_header_rows']}"
        )
        print(f"   old header: {e['old_header'][:6]}")
        print(f"   new header: {e['new_header'][:6]}")
        print(f"   new rows:   {e['new_sample'][:2]}")
    print(f"written {out / 'recovery.json'} and page images")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
