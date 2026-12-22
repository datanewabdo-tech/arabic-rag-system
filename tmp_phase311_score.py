import json

frozen = json.load(open("eval/ssb/production_100_review.json", encoding="utf-8"))
updates = json.load(open("eval/phase31/candidate_review_updates.json", encoding="utf-8"))
merged = {**frozen, **updates}
run = json.load(open("eval/phase30/results/phase311_100_final.json", encoding="utf-8"))


def effective(r, review):
    verdict = (review.get(r["id"]) or {}).get("verdict")
    if r.get("manual"):
        return verdict == "correct"
    if not r.get("passed"):
        return verdict == "correct"
    return verdict != "incorrect"


for label, review in (("frozen", frozen), ("candidate-re-review", merged)):
    n = sum(1 for r in run["results"] if effective(r, review))
    print(label, n, "/ 100")
print("updates:", len(updates))
