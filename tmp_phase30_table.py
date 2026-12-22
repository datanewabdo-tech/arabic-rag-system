import json
from pathlib import Path

d = json.load(open("eval/phase30/results/phase30_100.json", encoding="utf-8"))
rows = []
for r in d["results"]:
    best = max(
        (h["rerank"] for rt in r.get("retrieval") or [] for h in rt["hits"] if h.get("rerank") is not None),
        default=None,
    )
    rows.append(
        "| {id} | {lang} | {cat} | {route} | {auto} | {verdict} | {best} | {wall} |".format(
            id=r["id"],
            lang=r.get("lang", ""),
            cat=r.get("category", ""),
            route=r.get("route", ""),
            auto="PASS" if r.get("passed") else "FAIL",
            verdict=r.get("verdict") or "-",
            best="-" if best is None else f"{best:.3f}",
            wall=r.get("wall_s", "-"),
        )
    )
p = Path("docs/PHASE30_BASELINE_EVALUATION.md")
text = p.read_text(encoding="utf-8")
p.write_text(text.replace("<!--RESULTS_TABLE-->", "\n".join(rows)), encoding="utf-8")
print(len(rows))
