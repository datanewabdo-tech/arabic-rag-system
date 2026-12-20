"""WS7: authorization matrix for the retrieval path, all roles.

    python eval/phase37/run_auth_matrix.py

For each role (and no roles = unauthenticated) and several SSB/mixed questions,
run the real retriever and check that every returned hit's allowed_role_ids
intersects the principal's effective roles (including the scoped SSB widening
that the application itself applies). Read-only; no LLM.
"""

from __future__ import annotations

import json
from pathlib import Path

from pipeline_common import build_pipeline

OUT = Path(__file__).resolve().parent / "results" / "auth_matrix.json"

ROLES = ["", "chat_user", "uploader", "auditor", "admin", "super_admin", "ssb"]
QUESTIONS = [
    "What is the held vessel screening policy?",
    "What time range do the vessel events cover?",
    "Which datasets are available?",
    "What does the leave policy say about sick leave?",
    "Show all available SSB vessels",
]


def main() -> int:
    from app.core.settings import Settings
    from app.db.models import Role
    from app.services.rbac import ssb_role_ids
    from sqlalchemy import select

    settings = Settings()
    pipe, factory, _ = build_pipeline(settings)
    with factory() as s:
        ids = {r.name: r.id for r in s.scalars(select(Role))}
        effective = {name: ssb_role_ids(s, [ids[name]]) if name else [] for name in ROLES}
    out = {}
    for name in ROLES:
        roles = [ids[name]] if name else []
        hits = 0
        unauthorized = []
        files: set[str] = set()
        for question in QUESTIONS:
            res = pipe.retriever.search(question, roles, top_k=10)
            for h in res.hits + res.candidates:
                hits += 1
                files.add(h.file_name)
                if not set(h.allowed_role_ids) & set(effective[name]):
                    unauthorized.append({"question": question, "file": h.file_name})
        out[name or "unauthenticated"] = {
            "role_ids": roles,
            "effective_roles": effective[name],
            "hits_checked": hits,
            "distinct_files": sorted(files),
            "unauthorized_count": len(unauthorized),
            "unauthorized": unauthorized[:10],
        }
        print(name or "unauthenticated", "hits", hits, "unauthorized", len(unauthorized))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"written {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
