"""Show the calls and final text for selected cases of a results file.

usage: python3 tmp_case_detail.py <results.json> <id> [<id> ...]
"""
import json
import sys

doc = json.load(open(sys.argv[1], encoding="utf-8"))
want = set(sys.argv[2:])
for c in doc["cases"]:
    if c["id"] not in want:
        continue
    print("=" * 80)
    print(c["id"], c["status"], "route:", c.get("route"), "secs:", c.get("secs"))
    print("calls:", [(x["max_tokens"], x["finish"], x["ctok"]) for x in c.get("calls", [])])
    print("final:", " ".join((c.get("final") or "").split())[:500])
