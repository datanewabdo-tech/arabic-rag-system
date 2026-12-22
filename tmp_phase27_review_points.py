"""Which SSB points are excluded by review_ok? Read-only."""

from __future__ import annotations

import json
from collections import Counter

from qdrant_client import QdrantClient, models
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import get_engine


def main() -> int:
    s = Settings()
    q = QdrantClient(url=s.qdrant.url, api_key=s.qdrant.api_key.get_secret_value() or None)
    flt = models.Filter(
        must=[
            models.FieldCondition(key="corpus", match=models.MatchValue(value="ssb")),
            models.FieldCondition(key="review_ok", match=models.MatchValue(value=False)),
        ]
    )
    docs: Counter[str] = Counter()
    offset = None
    total = 0
    while True:
        pts, offset = q.scroll(
            s.qdrant.collection,
            scroll_filter=flt,
            limit=100,
            offset=offset,
            with_payload=["document_id"],
            with_vectors=False,
        )
        for p in pts:
            docs[str((p.payload or {}).get("document_id"))] += 1
            total += 1
        if offset is None:
            break
    with get_engine(s).connect() as c:
        rows = {
            str(r[0]): (str(r[1]), str(r[2]), int(r[3]))
            for r in c.execute(
                text(
                    "SELECT d.id, d.document_key, dv.status, "
                    "(SELECT count(*) FROM chunks ch WHERE ch.version_id = dv.id) "
                    "FROM documents d JOIN document_versions dv "
                    "ON dv.document_id = d.id AND dv.is_latest "
                    "WHERE d.id = ANY(:ids)"
                ),
                {"ids": [__import__("uuid").UUID(k) for k in docs]},
            )
        }
    print(json.dumps({"points": total, "documents": [
        {"id": k, "points": v, "db": rows.get(k)} for k, v in docs.items()
    ]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
