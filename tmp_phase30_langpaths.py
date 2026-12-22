import json

d = json.load(open("eval/phase30/results/phase30_100.json", encoding="utf-8"))
by = {r["id"]: r for r in d["results"]}
for rid in (
    "p_xl_resolutions_en",
    "p_xl_arms_ban_ar",
    "p_xl_screening_en",
    "p_xl_redsea_ar",
    "p_narr_navy_ar",
    "p_narr_red_sea_en",
    "p_narr_houthi_en",
    "p_xl_kanchana_ar",
):
    r = by[rid]
    hits = [(h["file"][:40], h.get("language"), h.get("rerank")) for rt in r.get("retrieval") or [] for h in rt["hits"]]
    print(rid, "| qlang", r.get("lang"), "| outcome nf=", r.get("not_found"), "verdict=", r.get("verdict"))
    for h in hits[:6]:
        print("   ", h)
