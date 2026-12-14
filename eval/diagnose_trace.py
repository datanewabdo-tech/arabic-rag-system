"""Stage-by-stage diagnostic trace for one question (read-only).

Records every stage the answer passes through: language, route, retrieval
(dense / sparse / RRF / rerank), selected parents, selected tables, the formatted
context with per-source token counts, the exact prompt, the raw answer, each
post-check, and the final answer. Nothing is persisted to the application DB.

    python eval/diagnose_trace.py "question" --out /tmp/trace.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.language import detect_language
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.generation import pipeline as P
from app.generation.table_sql import permitted_tables
from app.retrieval import search as S


def _top(hits: list[Any], n: int = 10) -> list[dict[str, Any]]:
    return [
        {
            "chunk_id": h.chunk_id,
            "page": h.page,
            "sheet": h.sheet,
            "file": h.file_name,
            "language": h.language,
            "fusion": round(h.fusion_score or 0.0, 4),
            "rerank": None if h.rerank_score is None else round(h.rerank_score, 4),
        }
        for h in hits[:n]
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--out", default="/tmp/trace.json")
    ap.add_argument("--roles", default="1,2,3,4,5")
    args = ap.parse_args()
    roles = [int(x) for x in args.roles.split(",")]
    settings = Settings()
    svc = production_services(settings)
    pipe = svc.pipeline()
    retriever = pipe.retriever
    q = args.question
    trace: dict[str, Any] = {"question": q, "roles": roles}
    trace["language"] = detect_language(q)
    trace["route"] = pipe._route(q)

    # --- retrieval (the same search the route performs) -------------------------
    t0 = time.perf_counter()
    res = retriever.search(q, roles, top_k=pipe.settings.retrieval.rerank_top_k)
    trace["retrieval_s"] = round(time.perf_counter() - t0, 2)
    trace["translation"] = res.translation
    trace["not_found"] = res.not_found
    trace["notes"] = res.notes
    trace["dense_hits"] = _top(res.candidates)
    trace["rrf_hits"] = _top(sorted(res.candidates, key=lambda h: h.fusion_score or 0, reverse=True))
    trace["rerank_hits"] = _top(sorted(res.candidates, key=lambda h: h.rerank_score or 0, reverse=True))
    trace["selected_hits"] = _top(res.hits)
    trace["parents"] = [
        {
            "parent_id": s.parent_id,
            "page": s.hits[0].page,
            "sheet": s.hits[0].sheet,
            "chars": len(s.text or ""),
            "children": [h.chunk_id for h in s.hits],
            "head": " ".join((s.text or "").split())[:160],
        }
        for s in res.sections
    ]
    # per-branch scores (dense only / sparse only), same filter as production
    flt = S.permission_filter(roles, include_needs_review=pipe.settings.retrieval.include_needs_review)
    dense_vec = retriever.embedder.embed([q])[0]
    d = retriever.client.query_points(
        retriever.collection, query=dense_vec, using=S.DENSE, query_filter=flt, limit=20, with_payload=True
    )
    trace["dense_only"] = [
        {"page": p.payload.get("page"), "file": p.payload.get("file_name"), "score": round(p.score, 4)}
        for p in d.points[:10]
    ]
    idx, vals = S.query_vector(q)
    if idx:
        sp = retriever.client.query_points(
            retriever.collection,
            query=S.models.SparseVector(indices=idx, values=vals),
            using=S.SPARSE,
            query_filter=flt,
            limit=20,
            with_payload=True,
        )
        trace["sparse_only"] = [
            {"page": p.payload.get("page"), "file": p.payload.get("file_name"), "score": round(p.score, 4)}
            for p in sp.points[:10]
        ]

    # --- table selection (table_calc only) --------------------------------------
    if trace["route"] == "table_calc":
        versions = list(dict.fromkeys(h.version_id for h in res.hits))[:3]
        with pipe.session_factory() as s:
            all_tables = permitted_tables(s, roles, versions or None, include_unreliable=True)
        ranked = P._rank_tables(all_tables, q)
        trace["tables_ranked"] = [
            {
                "name": tb.name,
                "page": tb.page,
                "sheet": tb.sheet,
                "score": P._table_match_score(tb, q),
                "structure_score": tb.structure_score,
                "schema_head": " ".join(tb.schema.split())[:120],
            }
            for tb in ranked[:8]
        ]

    # --- context construction --------------------------------------------------
    task = "fact" if trace["route"] not in P.TASKS else trace["route"]
    prompt_name = "answer_ar" if trace["language"] == "ar" else "answer_en"
    sources = P._sources_from_sections(res.sections) if res.sections else []
    tmpl = pipe.prompts[prompt_name]
    task_text = P.TASKS.get(task, "")
    task_line = task_text[trace["language"]] if isinstance(task_text, dict) else task_text
    overhead_values = {"sources": "", "question": q, "task": task_line}
    overhead = (
        pipe._count(tmpl.system.format(**overhead_values))
        + pipe._count(tmpl.user.format(**overhead_values))
        + 16
    )
    budget = max(
        pipe.settings.llm.max_context_tokens - tmpl.max_tokens - overhead - P.CONTEXT_SAFETY_MARGIN,
        256,
    )
    trace["budget"] = {
        "context_tokens": pipe.settings.llm.max_context_tokens,
        "output_reserved": tmpl.max_tokens,
        "prompt_overhead": overhead,
        "sources_budget": budget,
        "sources_before": len(sources),
        "per_source_chars": [len(s.text or "") for s in sources],
    }
    formatted, included = P._format_sources(sources, budget, pipe._count)
    trace["budget"]["sources_after"] = len(included)
    trace["budget"]["source_tokens"] = [pipe._count(x) for x in formatted.split("\n\n")] if formatted else []
    trace["formatted_context"] = formatted
    values = {"sources": formatted, "question": q, "task": task_line}
    trace["prompt"] = {
        "name": prompt_name,
        "version": tmpl.version,
        "system": tmpl.system.format(**values),
        "user": tmpl.user.format(**values),
    }

    # --- generation and each post-check ----------------------------------------
    t0 = time.perf_counter()
    raw, err = pipe._call(prompt_name, values)
    trace["generate_s"] = round(time.perf_counter() - t0, 2)
    trace["raw_answer"] = raw
    trace["llm_error"] = err
    t: dict[str, float] = {}
    if raw is not None:
        deduped = P._dedupe_and_cap(raw)
        trace["dedupe_changed"] = deduped != raw
        after_lang, fix = pipe._language_check(deduped, trace["language"], prompt_name, values, t)
        trace["language_fix"] = fix
        trace["after_language_check"] = after_lang
        after_script = pipe._script_check(after_lang, trace["language"], prompt_name, values, t)
        trace["script_changed"] = after_script != after_lang
        after_num = pipe._number_check(
            after_script, q, trace["language"], included, prompt_name, values, t
        )
        trace["number_changed"] = after_num != after_script
        final = P._finish(q, q, trace["language"], task, after_num, included, fix)
        if not final.not_found:
            final.text = pipe._quality_warning(final.text, trace["language"], included)
        trace["final"] = {
            "text": final.text,
            "route": final.route,
            "not_found": final.not_found,
            "sources": [
                {"n": s.n, "page": s.page, "sheet": s.sheet, "file": s.file_name}
                for s in final.sources
            ],
            "cited": final.cited,
        }
    trace["timings"] = t
    Path(args.out).write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: trace[k] for k in ("language", "route", "not_found", "retrieval_s")}, ensure_ascii=False))
    print(f"written {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
