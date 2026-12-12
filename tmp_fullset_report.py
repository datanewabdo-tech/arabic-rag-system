"""Summarise a full-set run: one block per question with the final answer.

usage: python3 tmp_fullset_report.py /tmp/fullset_prod.jsonl
"""
import json
import sys

path = sys.argv[1]
rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
fails = []
for r in rows:
    if r.get("kind") == "done":
        fails = r.get("fails", [])
        continue
    print("=" * 78)
    print(
        f"[{r['key']}] route={r['route']} lang={r['lang']} not_found={r['not_found']} "
        f"loop={r['loop']} lines={r['lines']} dups={r['dup_lines']} bare={r['bare_numbers']} "
        f"secs={r['total_secs']} cited={r['cited']} ok={r['ok']}"
    )
    print("calls:", [(c["max_tokens"], c["finish"], c["ctok"], c["secs"]) for c in r["answer_calls"]])
    print(r["final"])
print("=" * 78)
print("FAILS:", fails or "none")
