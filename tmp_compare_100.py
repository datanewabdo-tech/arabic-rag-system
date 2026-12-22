import json
import sys


def load(p: str) -> dict:
    return json.load(open(p, encoding="utf-8"))


old = load("eval/ssb/results/ssb_eval_production_100_1_0_12.json")
new = load(f"eval/ssb/results/ssb_eval_{sys.argv[1]}.json")
a = {r["id"]: r for r in old["results"]}
b = {r["id"]: r for r in new["results"]}
print("ids equal:", set(a) == set(b))
changed = [(k, a[k]["passed"], b[k]["passed"]) for k in a if a[k]["passed"] != b[k]["passed"]]
print("pass/fail changed:", changed)
old_fail = sorted(k for k in a if not a[k]["passed"])
new_fail = sorted(k for k in b if not b[k]["passed"])
print("old failed:", old_fail)
print("new failed:", new_fail)
print("same failed set:", old_fail == new_fail)
for k in a:
    ca = {c["name"]: c["ok"] for c in a[k]["checks"]}
    cb = {c["name"]: c["ok"] for c in b[k]["checks"]}
    if ca != cb:
        print("check change", k, {x: (ca.get(x), cb.get(x)) for x in set(ca) | set(cb) if ca.get(x) != cb.get(x)})
