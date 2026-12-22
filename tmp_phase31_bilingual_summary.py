import json
from collections import defaultdict

rows = json.load(open("eval/phase31/bilingual_labels.json", encoding="utf-8"))
by = defaultdict(list)
for r in rows:
    by[r["id"]].append(r)
out = []
for cid, rs in by.items():
    rel = [r for r in rs if r.get("relevance") == 1]
    if not rel:
        out.append({"id": cid, "error": rs[0].get("error")})
        continue

    def best(key):
        vals = [r[key] for r in rel if r.get(key)]
        return min(vals) if vals else None

    out.append(
        {
            "id": cid,
            "lang": rel[0]["lang"],
            "target_source_langs": sorted({r.get("source_lang") for r in rel if r.get("source_lang")}),
            "targets": len(rel),
            "dense_best_rank": best("dense_rank"),
            "sparse_best_rank": best("sparse_rank"),
            "fusion_best_rank": best("fusion_rank"),
            "rerank_best": max((r.get("rerank_score") or 0 for r in rel), default=0),
            "in_final_hits": any(r.get("in_final_hits") for r in rel),
            "negative_best_rerank": max(
                (r.get("rerank_score") or 0 for r in rs if r.get("relevance") == 0), default=0
            ),
        }
    )
print(json.dumps(out, ensure_ascii=False, indent=1))
