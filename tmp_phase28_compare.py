import json

files = {
    r: json.load(open(f"eval/ssb/results/inventory_eval_inventory_{r}.json", encoding="utf-8"))
    for r in ("chat_user", "admin", "super_admin", "ssb", "auditor")
}
base = {x["id"]: x["answer"] for x in files["chat_user"]["results"]}
for role, data in files.items():
    answers = {x["id"]: x["answer"] for x in data["results"]}
    same = sum(1 for k in base if answers.get(k) == base[k])
    print(
        role,
        "summary:",
        {k: data["summary"][k] for k in ("n", "passed", "rate", "p50_s", "p95_s")},
        "identical_answers_to_chat_user:",
        f"{same}/{len(base)}",
    )
ssb = {x["id"]: x["answer"] for x in files["ssb"]["results"]}
print("ssb unique answers:", sorted(set(ssb.values()))[:3])
