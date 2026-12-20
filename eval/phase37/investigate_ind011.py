"""WS1: reproduce and diagnose the ind011 failure (vessel-events time range).

Read-only: prints the route the pipeline chooses, whether the deterministic SSB
layer answers the question directly, and the first lines of the final answer.

    docker run --rm --network rag-prod_internal --env-file tmp_eval.env \
      -e PYTHONPATH=/work/backend -v D:\\arabic-rag-system:/work \
      -v D:\\arabic-rag-system\\models:/models:ro -v D:\\arabic-rag-system\\data:/data \
      -w /work rag-backend:<candidate> python eval/phase37/investigate_ind011.py
"""

from __future__ import annotations

import json
import sys

from pipeline_common import build_pipeline

QUESTIONS = [
    "What time range do the vessel events cover?",
    "ما الفترة الزمنية لأحداث السفن؟",
]


def main() -> int:
    from app.core.settings import Settings
    from app.generation import pipeline as pipeline_module
    from app.ssb import query as ssb_query

    settings = Settings()
    pipe, factory, roles = build_pipeline(settings)
    questions = sys.argv[1:] or QUESTIONS
    for question in questions:
        route = pipe._route(question)
        print(json.dumps({"question": question, "route": route}, ensure_ascii=False))

        seen = {
            "_SSB_QUESTION": bool(pipeline_module.QueryPipeline._SSB_QUESTION.search(question)),
            "_SSB_INTENT": bool(pipeline_module._SSB_INTENT.search(question)),
        }
        print(json.dumps({"ssb_gates": seen}))

        with factory() as session:
            direct = ssb_query.compute(question, "en", roles, session, pipe.storage)
        print(
            json.dumps(
                {
                    "ssb_compute_direct": None
                    if direct is None
                    else {"text": direct.text[:400], "sql": direct.sql},
                },
                ensure_ascii=False,
            )
        )

        answer = pipe.answer(question, roles)
        print(
            json.dumps(
                {
                    "answer_route": answer.route,
                    "not_found": answer.not_found,
                    "first_lines": (answer.text or "").splitlines()[:3],
                },
                ensure_ascii=False,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
