import json
from collections import Counter, defaultdict

run = json.load(open("eval/phase30/results/phase312_runA_final.json", encoding="utf-8"))
items = {json.loads(x)["id"]: json.loads(x) for x in open("eval/ssb/production_100_questions.jsonl", encoding="utf-8") if x.strip()}
frozen = json.load(open("eval/ssb/production_100_review.json", encoding="utf-8"))
u31 = json.load(open("eval/phase31/candidate_review_updates.json", encoding="utf-8"))
u312 = json.load(open("eval/phase312/candidate_review_updates.json", encoding="utf-8"))
merged = {**frozen, **u31, **u312}


def eff(r, review):
    v = (review.get(r["id"]) or {}).get("verdict")
    if r.get("manual"):
        return v == "correct"
    if not r["passed"]:
        return v == "correct"
    return v != "incorrect"


by_cat = defaultdict(lambda: {"n": 0, "frozen": 0, "remerged": 0})
for r in run["results"]:
    c = r.get("category") or "?"
    by_cat[c]["n"] += 1
    by_cat[c]["frozen"] += int(eff(r, frozen))
    by_cat[c]["remerged"] += int(eff(r, merged))
print("--- by category (n, frozen correct, merged correct) ---")
tot = {"n": 0, "frozen": 0, "remerged": 0}
for c in sorted(by_cat):
    v = by_cat[c]
    for k in tot:
        tot[k] += v[k]
    print(f"{c:22s} n={v['n']:3d} frozen={v['frozen']:3d} merged={v['remerged']:3d}")
print("TOTAL", tot)

print("\n--- Arabic questions (lang=ar in the set) ---")
arb = [r for r in run["results"] if (items.get(r["id"]) or {}).get("lang") == "ar"]
for r in arb:
    print(
        f"{r['id']:24s} route={r.get('route'):16s} auto={'PASS' if r['passed'] else 'FAIL'} "
        f"frozen={ (frozen.get(r['id']) or {}).get('verdict') } merged={ (merged.get(r['id']) or {}).get('verdict') } nf={r.get('not_found')}"
    )
print("Arabic n=", len(arb), "frozen correct=", sum(eff(r, frozen) for r in arb), "merged correct=", sum(eff(r, merged) for r in arb))

print("\n--- answers carrying an added identity caveat ---")
marks = ("NAME-ONLY LEAD", "AMBIGUOUS NAME", "IDENTITY CONFLICT", "مؤشر قائم", "اسم غامض", "تعارض هوية")
for r in run["results"]:
    a = r.get("answer") or ""
    if any(m in a for m in marks):
        i = min(a.find(m) for m in marks if m in a)
        print(f"{r['id']:26s} frozen={ (frozen.get(r['id']) or {}).get('verdict') } :: {a[i:i+180]}")

print("\n--- checks per question ---")
kinds = Counter()
for r in run["results"]:
    for c in r.get("checks") or []:
        kinds[c["name"].split(":")[0]] += 1
print(dict(kinds))
print("items with no explicit checks (fallback non_empty):", [r["id"] for r in run["results"] if not r.get("checks")])
