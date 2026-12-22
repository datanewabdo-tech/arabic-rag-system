import json
from collections import defaultdict

d = json.load(open("eval/ssb/results/ssb_eval_production_100_1_0_10.json", encoding="utf-8"))
cats = defaultdict(lambda: {"n": 0, "correct": 0, "incorrect": 0})
for r in d["results"]:
    c = cats[r["category"]]
    c["n"] += 1
    verdict = r.get("verdict")
    if r.get("manual"):
        ok = verdict == "correct"
    else:
        ok = bool(r["passed"]) and verdict != "incorrect"
        if not r["passed"] and verdict == "correct":
            ok = True
    c["correct" if ok else "incorrect"] += 1
for k in sorted(cats):
    v = cats[k]
    print(f"{k:20s} n={v['n']:3d} correct={v['correct']:3d} incorrect={v['incorrect']:3d}")
