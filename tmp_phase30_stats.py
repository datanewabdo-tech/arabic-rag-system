import json
import statistics
from collections import Counter

d = json.load(open("eval/phase30/results/phase30_100.json", encoding="utf-8"))
rows = d["results"]
out = {}
out["routes"] = Counter(str(r.get("route")) for r in rows)
out["language"] = Counter(r.get("lang") for r in rows)

def best(r):
    scores = []
    for rt in r.get("retrieval") or []:
        scores += [h["rerank"] for h in rt["hits"] if h.get("rerank") is not None]
    return max(scores) if scores else None

for lang in ("en", "ar"):
    vals = [best(r) for r in rows if r.get("lang") == lang and best(r) is not None]
    nf = sum(1 for r in rows if r.get("lang") == lang and r.get("not_found"))
    out[f"lang_{lang}"] = {
        "questions": sum(1 for r in rows if r.get("lang") == lang),
        "not_found": nf,
        "with_hits": len(vals),
        "best_rerank_p50": round(statistics.median(vals), 3) if vals else None,
        "best_rerank_p10": round(sorted(vals)[int(0.1 * (len(vals) - 1))], 3) if vals else None,
        "best_rerank_max": round(max(vals), 3) if vals else None,
        "below_0_22": sum(1 for v in vals if v < 0.22),
    }
rescored = [
    r
    for r in rows
    if any(
        "rescored" in n for rt in r.get("retrieval") or [] for n in rt.get("notes") or []
    )
]
out["cross_lingual_rescored"] = {
    "questions": len(rescored),
    "passed": sum(1 for r in rescored if r.get("passed")),
    "not_found": sum(1 for r in rescored if r.get("not_found")),
}
out["cross_lingual_gate_accepted"] = sum(
    1 for r in rows for rt in r.get("retrieval") or [] if "accepted by the cross-lingual gate" in (rt.get("notes") or [])
)
out["retrieval_calls"] = Counter(len(r.get("retrieval") or []) for r in rows)
out["table_calc_with_sql"] = sum(1 for r in rows if r.get("sql"))
out["llm_stats"] = {
    "questions_with_calls": sum(1 for r in rows if (r.get("stats") or {}).get("llm_calls")),
    "calls": sum((r.get("stats") or {}).get("llm_calls", 0) for r in rows),
    "prompt_tokens": sum((r.get("stats") or {}).get("llm_prompt_tokens", 0) for r in rows),
    "completion_tokens": sum((r.get("stats") or {}).get("llm_completion_tokens", 0) for r in rows),
    "cache_hits": sum((r.get("stats") or {}).get("llm_cache_hits", 0) for r in rows),
    "overflow_retries": sum((r.get("stats") or {}).get("context_overflow_retries", 0) for r in rows),
}
ctx = [sum(s["chars"] for s in rt["sections"]) for r in rows for rt in r.get("retrieval") or []]
out["context_chars"] = {
    "calls": len(ctx),
    "p50": statistics.median(ctx) if ctx else None,
    "p95": sorted(ctx)[int(0.95 * (len(ctx) - 1))] if ctx else None,
    "max": max(ctx) if ctx else None,
}
out["manual_verdicts"] = Counter(r.get("verdict") for r in rows if r.get("manual"))
print(json.dumps(out, ensure_ascii=False, indent=1))
