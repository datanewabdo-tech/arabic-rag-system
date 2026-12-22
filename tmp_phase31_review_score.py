import json

frozen = json.load(open("eval/ssb/production_100_review.json", encoding="utf-8"))
updates = {
    "p_doc_files_en": ("correct", "Documentation inventory now comes from the registry (4 files with real statuses)."),
    "p_mv_visits_en": ("correct", "Deterministic visits answer: recorded destinations, inferred stay areas, position count."),
    "p_geo_events_near_en": ("correct", "Events within 50 km of the vessel's last position, with distance and no boundary claim."),
    "p_st_categories_en": ("correct", "Dataset families ranked by ingested counts, explicitly not event/vessel types."),
    "p_ab_canal_yesterday_en": ("correct", "States historical coverage and offers a supported date range."),
    "p_ab_mmsi_from_news_en": ("correct", "Referent guard: asks for the missing item, no identity invented."),
    "p_ds_total_records_en": ("correct", "Registry total 1023, explicitly a document count."),
}
merged = {**frozen, **{k: {"verdict": v, "reason": r} for k, (v, r) in updates.items()}}
run = json.load(open("eval/phase30/results/phase31_100c.json", encoding="utf-8"))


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
