"""Post-deployment smoke for content/permission checks that need no HTTP login.

    python eval/phase37/deploy_smoke.py

Runs in the deployed image against the live services (Postgres, Qdrant, vLLM).
It is read-only: no document is uploaded, changed or deleted.
"""

from __future__ import annotations

import json

from pipeline_common import build_pipeline

CASES = [
    ("en_document", "What does Article 1 of the Universal Declaration of Human Rights say?", "udhr.pdf"),
    ("ar_document", "ماذا تقول المادة الأولى من الإعلان العالمي لحقوق الإنسان؟", "udhr.pdf"),
    ("en_ssb", "What time range do the vessel events cover?", "vessel-events coverage"),
    ("ar_ssb", "ما الفترة الزمنية لأحداث السفن؟", "vessel-events coverage"),
]


def main() -> int:
    from app.core.language import detect_language
    from app.core.settings import Settings
    from app.generation.pipeline import QueryPipeline

    settings = Settings()
    pipe, factory, roles = build_pipeline(settings)
    assert isinstance(pipe, QueryPipeline)
    out: dict[str, object] = {"roles": roles, "cases": []}
    for name, question, expected in CASES:
        ans = pipe.answer(question, roles)
        text = ans.text or ""
        out["cases"].append(
            {
                "name": name,
                "question": question,
                "route": ans.route,
                "not_found": bool(ans.not_found),
                "expected_present": expected.lower() in text.lower()
                or any(expected.lower() in (s.file_name or "").lower() for s in ans.sources or []),
                "source_names": [s.file_name for s in ans.sources or []],
                "answer_language": detect_language(text),
                "question_language": "ar" if any("\u0600" <= c <= "\u06ff" for c in question) else "en",
                "text": text[:300],
            }
        )
    # Restricted-document check: chat_user must not receive restricted SSB rows.
    res = pipe.retriever.search("What is the maximum salary for grade A?", roles, top_k=10)
    restricted_files = {"salary_scale_confidential.xlsx", "restructuring_plan_2027.pdf", "board_resolution_protected.pdf"}
    leaked = [
        h.file_name
        for h in res.hits + res.candidates
        if h.file_name in restricted_files and not set(h.allowed_role_ids) & set(roles)
    ]
    out["restricted_check"] = {
        "hits": len(res.hits),
        "unauthorized_restricted_hits": leaked,
        "all_hits_role_allowed": all(set(h.allowed_role_ids) & set(roles) for h in res.hits + res.candidates),
    }
    # Streaming payload shape (in-process; an authenticated HTTP stream needs credentials).
    from app.api.chat import _sse

    ans = pipe.answer("What time range do the vessel events cover?", roles)
    event = _sse(
        "answer",
        {
            "content": ans.text,
            "sources": [{"n": s.n, "file_name": s.file_name, "excerpt": (s.text or "")[:120]} for s in ans.sources or []],
            "verification": ans.verification,
            "coverage": ans.coverage,
        },
    )
    out["stream_shape"] = {
        "has_answer_event": "event: answer" in event,
        "forbidden_fields": [x for x in ("EvidenceLedger", "raw_evidence", "allowed_role_ids") if x in event],
        "has_data_line": "data: " in event,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
