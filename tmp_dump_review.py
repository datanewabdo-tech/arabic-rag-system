import json

d = json.load(open("eval/ssb/results/ssb_eval_production_100_1_0_10.json", encoding="utf-8"))
out = []
for r in d["results"]:
    if r.get("manual") or not r["passed"]:
        checks = ", ".join(f"{c['name']}={'ok' if c['ok'] else 'FAIL'}" for c in r["checks"])
        out += [
            "=" * 100,
            f"ID: {r['id']}  CAT: {r['category']}  LANG: {r['lang']}  "
            f"ROUTE: {r.get('route')}  NF: {r.get('not_found')}  AUTO: {r['passed']}",
            "Q: " + r["question"],
            "EXPECTED: " + (r.get("expected") or ""),
            "CHECKS: " + checks,
            "SOURCES: " + "; ".join(r.get("sources") or []),
            "ANSWER: " + (r.get("answer") or ""),
        ]
open("tmp_prod100_review_1010.txt", "w", encoding="utf-8").write("\n".join(out))
print(len(out))
