import json

d = json.load(open("eval/phase30/results/phase30_100.json", encoding="utf-8"))
out = []
for r in d["results"]:
    if r.get("passed") and r.get("verdict") != "incorrect":
        continue
    out.append("=" * 110)
    out.append(
        f"ID {r['id']} | {r['category']} | {r['lang']} | route={r.get('route')} | "
        f"nf={r.get('not_found')} | auto={r.get('passed')} | verdict={r.get('verdict')}"
    )
    out.append("Q: " + r["question"])
    out.append("EXPECTED: " + (r.get("expected") or ""))
    out.append("ANSWER: " + (r.get("answer") or ""))
    out.append("CHECKS: " + ", ".join(f"{c['name']}={'ok' if c['ok'] else 'FAIL'}" for c in r.get("checks", [])))
    out.append("SOURCES: " + "; ".join(f"[{s['n']}] {s['file']} {s.get('page') or s.get('sheet') or ''} ({s['kind']})" for s in r.get("sources", [])))
    out.append("TIMINGS: " + json.dumps(r.get("timings_ms")))
    for i, rt in enumerate(r.get("retrieval") or []):
        out.append(
            f"-- retrieval {i}: q={rt['query'][:90]!r} lang={rt['language']} "
            f"translation={str(rt['translation'])[:80]!r} not_found={rt['not_found']} notes={rt['notes']}"
        )
        out.append(
            "   candidates: "
            + ", ".join(
                f"{c['file']}#p{c.get('page')} fusion={c['fusion']} rerank={c['rerank']}"
                for c in rt["candidates"][:12]
            )
        )
        out.append(
            "   hits: "
            + ", ".join(f"{h['file']}#p{h.get('page')} rerank={h['rerank']}" for h in rt["hits"])
        )
        out.append(
            f"   sections: {len(rt['sections'])} chars={[s['chars'] for s in rt['sections']]}"
        )
open("tmp_phase30_failures.txt", "w", encoding="utf-8").write("\n".join(out))
print(len(out))
