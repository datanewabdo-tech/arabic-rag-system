"""Phase 3.0 baseline diagnostic: run an SSB eval with full retrieval artefacts.

    python eval/phase30/run_baseline_diagnostic.py --dataset production_100_questions.jsonl \
        --label phase30_100 --dir /work/eval/ssb

Wraps the real production pipeline (no code change) and records, per question:
answer, route, sources, SQL, timings, LLM/token stats, and every retrieval call
with its candidates, fusion and reranker scores, selected sections and notes.

Read-only for documents/indexes. Point POSTGRES_HOST at a disposable clone when
the pipeline's LLM cache must not be written to production.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine

STAT_KEYS = (
    "llm_calls",
    "llm_prompt_tokens",
    "llm_completion_tokens",
    "llm_cache_hits",
    "llm_failures",
    "context_overflow_retries",
    "sql_failures",
    "table_calc_preferred_text",
    "table_calc_unreliable_table",
    "sql_unused_result",
)


def _search_record(res: Any) -> dict[str, Any]:
    def hit(h: Any) -> dict[str, Any]:
        return {
            "chunk_id": h.chunk_id,
            "document_id": h.document_id,
            "file": h.file_name,
            "page": h.page,
            "slide": h.slide,
            "sheet": h.sheet,
            "heading": h.heading_path,
            "language": h.language,
            "fusion": round(h.fusion_score, 4),
            "rerank": None if h.rerank_score is None else round(h.rerank_score, 4),
            "parent_id": h.parent_id,
        }

    return {
        "query": res.query,
        "language": res.language,
        "translation": res.translation,
        "not_found": res.not_found,
        "notes": res.notes,
        "timings_ms": {k: round(v, 1) for k, v in res.timings_ms.items()},
        "n_candidates": len(res.candidates),
        "n_hits": len(res.hits),
        "candidates": [hit(h) for h in res.candidates],
        "hits": [hit(h) for h in res.hits],
        "sections": [
            {
                "parent_id": s.parent_id,
                "chars": len(s.text or ""),
                "hits": [h.chunk_id for h in s.hits],
                "preview": (s.text or "")[:400],
            }
            for s in res.sections
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="production_100_questions.jsonl")
    ap.add_argument("--label", default="phase30")
    ap.add_argument("--dir", default="eval/ssb", help="directory holding the dataset")
    ap.add_argument("--role", default="chat_user")
    ap.add_argument("--review", default="eval/ssb/production_100_review.json")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    data_dir = Path(args.dir)
    items = [
        json.loads(x)
        for x in (data_dir / args.dataset).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]
    if args.only:
        keep = {x.strip() for x in args.only.split(",")}
        items = [i for i in items if i["id"] in keep]
    review = {}
    review_path = Path(args.review)
    if review_path.exists():
        review = json.loads(review_path.read_text(encoding="utf-8"))
    sys.path.insert(0, str(data_dir.resolve()))
    from run_ssb_eval import _score  # noqa: E402  (existing scorer)

    settings = Settings()
    pipeline = production_services(settings).pipeline()
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as session:
        role = session.scalar(select(Role).where(Role.name == args.role))
    if role is None:
        raise SystemExit(f"role {args.role} not found")
    roles = [role.id]

    records: list[dict[str, Any]] = []
    retrieval: list[dict[str, Any]] = []
    original_search = pipeline.retriever.search

    def search(*a: Any, **kw: Any) -> Any:
        res = original_search(*a, **kw)
        retrieval.append(_search_record(res))
        return res

    pipeline.retriever.search = search  # type: ignore[method-assign]
    out: list[dict[str, Any]] = []
    for item in items:
        retrieval.clear()
        before = Counter({k: pipeline.stats.get(k, 0) for k in STAT_KEYS})
        t0 = time.perf_counter()
        try:
            ans = pipeline.answer(item["question"], roles)
        except Exception as exc:  # noqa: BLE001
            out.append(
                {
                    "id": item["id"],
                    "question": item["question"],
                    "exception": f"{type(exc).__name__}: {exc}",
                    "passed": False,
                }
            )
            print(f"[FAIL] {item['id']} exception {exc}", flush=True)
            continue
        wall = time.perf_counter() - t0
        after = Counter({k: pipeline.stats.get(k, 0) for k in STAT_KEYS})
        scored = _score(item, ans)
        scored.update(
            {
                "manual": item.get("review") == "manual",
                "standalone": ans.standalone_question,
                "language": ans.language,
                "sql": ans.sql,
                "timings_ms": ans.timings_ms,
                "wall_s": round(wall, 2),
                "stats": {k: after[k] - before[k] for k in STAT_KEYS if after[k] - before[k]},
                "sources": [
                    {
                        "n": s.n,
                        "kind": s.kind,
                        "file": s.file_name,
                        "page": s.page,
                        "slide": s.slide,
                        "sheet": s.sheet,
                        "heading": s.heading_path,
                        "chunk_ids": s.chunk_ids,
                        "chars": len(s.text or ""),
                        "unreliable": s.unreliable,
                    }
                    for s in ans.sources or []
                ],
                "cited": ans.cited,
                "invalid_citations": ans.invalid_citations,
                "language_fix": ans.language_fix,
                "llm_error": ans.llm_error,
                "retrieval": list(retrieval),
                "answer_state": getattr(ans, "answer_state", None),
                "verdict": (review.get(item["id"]) or {}).get("verdict"),
                "verdict_reason": (review.get(item["id"]) or {}).get("reason"),
            }
        )
        out.append(scored)
        records.append(scored)
        print(
            f"[{'PASS' if scored['passed'] else 'FAIL'}] {item['id']} route={scored.get('route')} "
            f"nf={scored.get('not_found')} wall={scored['wall_s']}s "
            f"calls={scored['stats'].get('llm_calls', 0)} "
            f"tok={scored['stats'].get('llm_prompt_tokens', 0)}/"
            f"{scored['stats'].get('llm_completion_tokens', 0)}",
            flush=True,
        )

    def effective(r: dict[str, Any]) -> bool:
        if r.get("manual"):
            return r.get("verdict") == "correct"
        if not r.get("passed"):
            return r.get("verdict") == "correct"
        return r.get("verdict") != "incorrect"

    lat = sorted(r.get("wall_s") or 0 for r in records if "wall_s" in r)
    summary = {
        "label": args.label,
        "dataset": args.dataset,
        "role": args.role,
        "n": len(out),
        "auto_passed": sum(1 for r in records if r.get("passed")),
        "auto_failed": sum(1 for r in records if not r.get("passed")),
        "effective_correct": sum(1 for r in out if effective(r)),
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
        "llm_calls": sum((r.get("stats") or {}).get("llm_calls", 0) for r in records),
        "prompt_tokens": sum((r.get("stats") or {}).get("llm_prompt_tokens", 0) for r in records),
        "completion_tokens": sum(
            (r.get("stats") or {}).get("llm_completion_tokens", 0) for r in records
        ),
    }
    outp = Path("eval/phase30/results") / f"{args.label}.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(
        json.dumps({"summary": summary, "results": out}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {outp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
