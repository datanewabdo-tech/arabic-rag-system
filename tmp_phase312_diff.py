import json

a = json.load(open("eval/phase30/results/phase30_100.json", encoding="utf-8"))
b = json.load(open("eval/phase30/results/phase312_runA_cached.json", encoding="utf-8"))
ia = {r["id"]: r for r in a["results"]}
ib = {r["id"]: r for r in b["results"]}
changed = [k for k in ia if ia[k].get("answer") != ib[k].get("answer")]
print("changed answers:", len(changed))
labels = [k for k in changed if any(m in (ib[k].get("answer") or "") for m in ("NAME-ONLY LEAD", "AMBIGUOUS NAME", "IDENTITY CONFLICT", "مؤشر قائم", "اسم غامض", "تعارض هوية"))]
print("with new identity labels:", labels)
for k in changed:
    print("=" * 100)
    print(k, "| verdict", ib[k].get("verdict"), "| auto", ib[k].get("passed"), "| state", ib[k].get("answer_state"), "| route", ia[k].get("route"), "->", ib[k].get("route"))
    print("OLD:", (ia[k].get("answer") or "")[:220].replace("\n", " | "))
    print("NEW:", (ib[k].get("answer") or "")[:320].replace("\n", " | "))
