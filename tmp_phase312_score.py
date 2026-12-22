import json

frozen = json.load(open("eval/ssb/production_100_review.json", encoding="utf-8"))
u31 = json.load(open("eval/phase31/candidate_review_updates.json", encoding="utf-8"))
u312 = json.load(open("eval/phase312/candidate_review_updates.json", encoding="utf-8"))
run = json.load(open("eval/phase30/results/phase312_runB_uncached.json", encoding="utf-8"))


def effective(r, review):
    verdict = (review.get(r["id"]) or {}).get("verdict")
    if r.get("manual"):
        return verdict == "correct"
    if not r.get("passed"):
        return verdict == "correct"
    return verdict != "incorrect"


for label, review in (
    ("frozen", frozen),
    ("+3.1 re-review", {**frozen, **u31}),
    ("+3.1.2 re-review", {**frozen, **u31, **u312}),
):
    n = sum(1 for r in run["results"] if effective(r, review))
    print(label, n, "/ 100")
