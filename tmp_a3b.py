"""A3(b): per CSV/XLSX question, show route, SQL, passages and answer.

usage: python3 tmp_a3b.py <results.json>
"""
import json
import sys

rows = json.load(open(sys.argv[1], encoding="utf-8"))["cases"]
for r in rows:
    if r.get("document") not in ("airtravel.csv", "file_example_XLSX_1000.xlsx"):
        continue
    print("=" * 90)
    print(f"[{r['id']}] {r['question']}")
    print(
        f"  status={r['status']} route={r.get('route')} not_found={r.get('not_found')} "
        f"secs={r.get('secs')} cited={r.get('cited_pages')}"
    )
    print(f"  sql={r.get('sql')!r}")
    srcs = r.get("sources") or []
    months = sum(s["text"].count("Month:") for s in srcs)
    print(f"  sources={len(srcs)} (rows reaching the model, 'Month:' lines: {months})")    for s in srcs:
        print(f"   - {s['document']} sheet={s.get('sheet')} first80={s['text'][:80]!r}")
    print("  answer:", " ".join((r.get("final") or "").split())[:400])
