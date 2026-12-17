"""Read-only production integrity snapshot used around SSB deployments.

Prints one JSON object with PostgreSQL counts, role visibility grants and the
Qdrant point count. It never writes to any store.
"""

from __future__ import annotations

import json

from qdrant_client import QdrantClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.db.session import get_engine

COUNT_TABLES = (
    "documents",
    "document_versions",
    "chunks",
    "units",
    "tables",
    "users",
    "conversations",
    "messages",
)

SSB_DOCS_SQL = text(
    """
    SELECT COUNT(DISTINCT d.id)
    FROM documents d
    JOIN document_roles dr ON dr.document_id = d.id
    JOIN roles r ON r.id = dr.role_id
    WHERE d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL AND r.name = :role
    """
)

SSB_TABLES_SQL = text(
    """
    SELECT COUNT(DISTINCT t.id)
    FROM tables t
    JOIN document_versions dv ON dv.id = t.version_id
    JOIN documents d ON d.id = dv.document_id
    JOIN document_roles dr ON dr.document_id = d.id
    JOIN roles r ON r.id = dr.role_id
    WHERE d.document_key LIKE 'ssb:%' AND dv.is_latest = TRUE AND r.name = :role
    """
)


def main() -> int:
    settings = Settings()
    engine = get_engine(settings)
    with Session(engine) as session:
        counts = {
            name: int(session.scalar(text(f"SELECT COUNT(*) FROM {name}")) or 0)
            for name in COUNT_TABLES
        }
        ssb_documents = int(
            session.scalar(
                text(
                    "SELECT COUNT(*) FROM documents "
                    "WHERE document_key LIKE 'ssb:%' AND deleted_at IS NULL"
                )
            )
            or 0
        )
        roles = [str(name) for name in session.scalars(text("SELECT name FROM roles ORDER BY name"))]
        grants = {
            role: {
                "ssb_documents": int(session.scalar(SSB_DOCS_SQL, {"role": role}) or 0),
                "ssb_tables": int(session.scalar(SSB_TABLES_SQL, {"role": role}) or 0),
            }
            for role in roles
        }
        revision = session.scalar(text("SELECT version_num FROM alembic_version"))

    client = QdrantClient(
        url=settings.qdrant.url,
        api_key=settings.qdrant.api_key.get_secret_value() or None,
    )
    collection = client.get_collection(settings.qdrant.collection)
    qdrant = {
        "collection": settings.qdrant.collection,
        "alias": settings.qdrant.collection_alias,
        "points_count": int(collection.points_count or 0),
    }
    print(
        json.dumps(
            {
                "db_revision": revision,
                "counts": counts,
                "ssb_documents": ssb_documents,
                "role_grants": grants,
                "qdrant": qdrant,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
