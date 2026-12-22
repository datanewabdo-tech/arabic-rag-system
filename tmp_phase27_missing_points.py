"""Why do some SSB documents have no Qdrant points? Read-only."""

from __future__ import annotations

import json
from collections import Counter, defaultdict

from qdrant_client import QdrantClient
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import get_engine

SSB = "d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL"


def main() -> int:
    s = Settings()
    engine = get_engine(s)
    q = QdrantClient(url=s.qdrant.url, api_key=s.qdrant.api_key.get_secret_value() or None)
    indexed: set[str] = set()
    offset = None
    while True:
        points, offset = q.scroll(
            s.qdrant.collection,
            limit=1000,
            offset=offset,
            with_payload=["document_id"],
            with_vectors=False,
        )
        for p in points:
            did = str((p.payload or {}).get("document_id") or "")
            if did:
                indexed.add(did)
        if offset is None:
            break
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT d.id, d.document_key, dv.id, dv.status, dv.status_reason, "
                " (SELECT count(*) FROM chunks ch WHERE ch.version_id = dv.id), "
                " (SELECT count(*) FROM units u WHERE u.version_id = dv.id AND u.needs_review) "
                "FROM documents d JOIN document_versions dv ON dv.document_id = d.id AND dv.is_latest "
                f"WHERE {SSB}"
            )
        ).all()
    missing = [r for r in rows if str(r[0]) not in indexed]
    print("missing:", len(missing), "of", len(rows))
    print("status:", Counter(str(r[3]) for r in missing))
    print("chunks:", Counter(int(r[5]) for r in missing).most_common(10))
    print("needs_review units:", Counter(int(r[6]) for r in missing).most_common(10))
    per_key: dict[str, int] = defaultdict(int)
    for r in missing:
        per_key[str(r[1]).split(":")[1] if ":" in str(r[1]) else str(r[1])] += 1
    print("by family:", dict(sorted(per_key.items(), key=lambda kv: -kv[1])[:12]))
    print(
        json.dumps([list(r) for r in missing[:8]], ensure_ascii=False, default=str, indent=1)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
