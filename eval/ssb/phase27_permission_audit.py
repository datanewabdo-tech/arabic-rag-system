"""Read-only SSB document/file permission audit (Phase 2.7).

Reports, from the live database and Qdrant (nothing is written):
* SSB documents, versions (files) and their role grants per role;
* the documents each role can see, honouring the SSB administrative
  permissions when they exist;
* whether every SSB point's ``allowed_role_ids`` payload matches the
  document's PostgreSQL grants (missing/inconsistent permission metadata);
* the structured-table grants per role (audited only; not changed).
"""

from __future__ import annotations

import json
from collections import defaultdict

from qdrant_client import QdrantClient
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import get_engine

SSB = "d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL"
ADMIN_PERMS = ("view_all_ssb_documents", "view_all_documents_admin")


def main() -> int:
    s = Settings()
    engine = get_engine(s)
    out: dict[str, object] = {}
    with engine.connect() as c:
        roles = {r[1]: r[0] for r in c.execute(text("SELECT id, name FROM roles")).all()}
        out["roles"] = roles
        perms: dict[str, list[str]] = defaultdict(list)
        for rn, pn in c.execute(
            text(
                "SELECT r.name, p.name FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id ORDER BY r.name, p.name"
            )
        ):
            perms[rn].append(pn)
        out["role_permissions"] = dict(perms)
        out["ssb_documents"] = c.execute(
            text(f"SELECT count(*) FROM documents d WHERE {SSB}")
        ).scalar()
        out["ssb_versions"] = c.execute(
            text(
                "SELECT count(*) FROM document_versions dv JOIN documents d ON d.id = dv.document_id "
                f"WHERE {SSB}"
            )
        ).scalar()
        out["ssb_latest_versions"] = c.execute(
            text(
                "SELECT count(*) FROM document_versions dv JOIN documents d ON d.id = dv.document_id "
                f"WHERE {SSB} AND dv.is_latest"
            )
        ).scalar()
        granted: dict[str, int] = {}
        for rn, rid in roles.items():
            granted[rn] = int(
                c.execute(
                    text(
                        "SELECT count(DISTINCT d.id) FROM documents d "
                        "JOIN document_roles dr ON dr.document_id = d.id "
                        f"WHERE {SSB} AND dr.role_id = :rid"
                    ),
                    {"rid": rid},
                ).scalar()
                or 0
            )
        total = int(out["ssb_documents"] or 0)
        accessible: dict[str, dict[str, object]] = {}
        for rn, rid in roles.items():
            admin = any(p in perms.get(rn, []) for p in ADMIN_PERMS)
            accessible[rn] = {
                "granted": granted[rn],
                "administrative_access": admin,
                "accessible": total if admin else granted[rn],
                "inaccessible": 0 if admin else total - granted[rn],
            }
        out["documents_per_role"] = accessible
        out["structured_table_grants"] = [
            list(r)
            for r in c.execute(
                text(
                    "SELECT r.name, count(DISTINCT t.id) FROM tables t "
                    "JOIN document_versions dv ON dv.id = t.version_id "
                    "JOIN documents d ON d.id = dv.document_id "
                    "JOIN document_roles dr ON dr.document_id = d.id "
                    "JOIN roles r ON r.id = dr.role_id "
                    f"WHERE {SSB} AND dv.is_latest GROUP BY r.name ORDER BY r.name"
                )
            ).all()
        ]
        db_doc_roles: dict[str, set[int]] = defaultdict(set)
        for did, rid in c.execute(
            text(
                "SELECT d.id, dr.role_id FROM documents d JOIN document_roles dr "
                f"ON dr.document_id = d.id WHERE {SSB}"
            )
        ):
            db_doc_roles[str(did)].add(int(rid))
        doc_status = {
            str(r[0]): {"status": str(r[1]), "chunks": int(r[2])}
            for r in c.execute(
                text(
                    "SELECT d.id, dv.status, "
                    "(SELECT count(*) FROM chunks ch WHERE ch.version_id = dv.id) "
                    "FROM documents d JOIN document_versions dv "
                    f"ON dv.document_id = d.id AND dv.is_latest WHERE {SSB}"
                )
            )
        }

    q = QdrantClient(url=s.qdrant.url, api_key=s.qdrant.api_key.get_secret_value() or None)
    payload_doc_roles: dict[str, set[int]] = defaultdict(set)
    points_by_doc: dict[str, int] = defaultdict(int)
    offset = None
    while True:
        points, offset = q.scroll(
            s.qdrant.collection,
            limit=1000,
            offset=offset,
            with_payload=["allowed_role_ids", "document_id"],
            with_vectors=False,
        )
        for p in points:
            pl = p.payload or {}
            did = str(pl.get("document_id") or "")
            if did not in db_doc_roles:  # only SSB documents
                continue
            points_by_doc[did] += 1
            payload_doc_roles[did] |= {int(r) for r in pl.get("allowed_role_ids") or []}
        if offset is None:
            break
    missing = [d for d in db_doc_roles if d not in payload_doc_roles]
    mismatched = {
        d: {
            "db": sorted(db_doc_roles[d]),
            "payload": sorted(payload_doc_roles.get(d, set())),
        }
        for d in db_doc_roles
        if d in payload_doc_roles and payload_doc_roles[d] != db_doc_roles[d]
    }
    missing_status: dict[str, int] = defaultdict(int)
    for d in missing:
        missing_status[doc_status.get(d, {}).get("status", "?")] += 1
    out["qdrant"] = {
        "ssb_documents_with_points": len(payload_doc_roles),
        "ssb_points": sum(points_by_doc.values()),
        "documents_without_points": len(missing),
        "documents_without_points_status": dict(missing_status),
        "documents_with_mismatched_roles": len(mismatched),
        "mismatch_examples": dict(list(mismatched.items())[:5]),
        "documents_with_zero_points_examples": missing[:5],
    }
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
