"""Read-only Phase 2.7 permission audit (no writes)."""

from __future__ import annotations

import json
from collections import Counter

from qdrant_client import QdrantClient, models
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import get_engine

SSB_DOCS = "document_key LIKE 'ssb:%' AND deleted_at IS NULL"


def main() -> int:
    s = Settings()
    engine = get_engine(s)
    out: dict[str, object] = {}
    with engine.connect() as c:
        roles = c.execute(text("SELECT id, name, description FROM roles ORDER BY id")).all()
        out["roles"] = [list(r) for r in roles]
        perms = c.execute(
            text(
                "SELECT r.name, p.name FROM role_permissions rp "
                "JOIN roles r ON r.id = rp.role_id JOIN permissions p ON p.id = rp.permission_id "
                "ORDER BY r.name, p.name"
            )
        ).all()
        out["role_permissions"] = {}
        for rn, pn in perms:
            out["role_permissions"].setdefault(rn, []).append(pn)  # type: ignore[union-attr]
        users = c.execute(
            text(
                "SELECT u.username, array_agg(r.name ORDER BY r.name) FROM users u "
                "LEFT JOIN user_roles ur ON ur.user_id = u.id "
                "LEFT JOIN roles r ON r.id = ur.role_id GROUP BY u.username ORDER BY u.username"
            )
        ).all()
        out["users"] = [list(u) for u in users]
        out["ssb_documents"] = c.execute(
            text(f"SELECT count(*) FROM documents WHERE {SSB_DOCS}")
        ).scalar()
        role_counts = c.execute(
            text(
                "SELECT r.name, count(DISTINCT d.id) FROM documents d "
                f"JOIN document_roles dr ON dr.document_id = d.id JOIN roles r ON r.id = dr.role_id "
                f"WHERE {SSB_DOCS} GROUP BY r.name ORDER BY r.name"
            )
        ).all()
        out["ssb_documents_per_role"] = [list(r) for r in role_counts]
        non_ssb = c.execute(
            text(
                "SELECT r.name, count(DISTINCT d.id) FROM documents d "
                "JOIN document_roles dr ON dr.document_id = d.id JOIN roles r ON r.id = dr.role_id "
                "WHERE (d.document_key NOT LIKE 'ssb:%' OR d.document_key IS NULL) "
                "AND d.deleted_at IS NULL GROUP BY r.name ORDER BY r.name"
            )
        ).all()
        out["non_ssb_documents_per_role"] = [list(r) for r in non_ssb]
        out["ssb_role_sets"] = [
            list(r)
            for r in c.execute(
                text(
                    "SELECT roles, count(*) FROM ("
                    " SELECT d.id, string_agg(r.name, ',' ORDER BY r.name) AS roles"
                    " FROM documents d JOIN document_roles dr ON dr.document_id = d.id"
                    " JOIN roles r ON r.id = dr.role_id "
                    f" WHERE {SSB_DOCS} GROUP BY d.id) x GROUP BY roles ORDER BY count(*) DESC"
                )
            ).all()
        ]
        out["ssb_created_by"] = [
            list(r)
            for r in c.execute(
                text(
                    "SELECT COALESCE(u.username, 'NULL'), count(*) FROM documents d "
                    "LEFT JOIN users u ON u.id = d.created_by "
                    f"WHERE {SSB_DOCS} GROUP BY u.username ORDER BY count(*) DESC"
                )
            ).all()
        ]
        out["document_without_roles"] = c.execute(
            text(
                "SELECT count(*) FROM documents d WHERE "
                f"{SSB_DOCS} AND NOT EXISTS (SELECT 1 FROM document_roles dr WHERE dr.document_id = d.id)"
            )
        ).scalar()

    q = QdrantClient(url=s.qdrant.url, api_key=s.qdrant.api_key.get_secret_value() or None)
    ids = {rid: name for rid, name, _ in roles}
    combos: Counter[tuple[str, ...]] = Counter()
    corpus_counts: Counter[str] = Counter()
    offset = None
    while True:
        points, offset = q.scroll(
            s.qdrant.collection,
            limit=1000,
            offset=offset,
            with_payload=["allowed_role_ids", "corpus", "document_id"],
            with_vectors=False,
        )
        for p in points:
            pl = p.payload or {}
            corpus_counts[str(pl.get("corpus"))] += 1
            combo = tuple(sorted(ids.get(int(r), f"?{r}") for r in pl.get("allowed_role_ids") or []))
            combos[combo] += 1
        if offset is None:
            break
    out["qdrant_corpus_counts"] = dict(corpus_counts)
    out["qdrant_allowed_role_combos"] = [
        {"roles": list(k), "points": v} for k, v in combos.most_common(15)
    ]
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
