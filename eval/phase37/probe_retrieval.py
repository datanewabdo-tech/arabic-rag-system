"""Diagnostic: one retrieval call with candidates, rerank scores and notes.

    python eval/phase37/probe_retrieval.py "question" [--roles chat_user]

Read-only. Used to separate a retrieval failure from an answer-generation one.
"""

from __future__ import annotations

import argparse
import json

from pipeline_common import build_pipeline


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--roles", default="chat_user")
    ap.add_argument("--top-k", type=int, default=8)
    args = ap.parse_args()
    from sqlalchemy import select

    from app.core.settings import Settings
    from app.db.models import Role

    settings = Settings()
    pipe, factory, _ = build_pipeline(settings)
    with factory() as s:
        role_ids = [
            s.scalar(select(Role.id).where(Role.name == r.strip())) for r in args.roles.split(",")
        ]
    res = pipe.retriever.search(args.question, role_ids, top_k=args.top_k)
    print(
        json.dumps(
            {
                "query": res.query,
                "language": res.language,
                "translation": res.translation,
                "not_found": res.not_found,
                "notes": res.notes,
                "timings_ms": {k: round(v, 1) for k, v in res.timings_ms.items()},
                "candidates": [
                    {
                        "file": h.file_name,
                        "page": h.page,
                        "sheet": h.sheet,
                        "rerank": None if h.rerank_score is None else round(h.rerank_score, 4),
                        "fusion": round(h.fusion_score, 4),
                        "preview": (h.text or "")[:120],
                    }
                    for h in res.candidates[:12]
                ],
                "hits": [
                    {
                        "file": h.file_name,
                        "rerank": None if h.rerank_score is None else round(h.rerank_score, 4),
                        "preview": (h.text or "")[:120],
                    }
                    for h in res.hits
                ],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
