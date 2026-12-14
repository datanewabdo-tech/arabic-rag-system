"""One-off, idempotent backfill for the 2026-12-14 accuracy hardening.

1. Qdrant payload ``review_ok`` on every chunk point (false for needs_review
   document versions) + a payload index so the retrieval filter stays cheap.
2. Table registry structure score/flags computed from the stored column names,
   a warning in the SQL schema description, and a unit quality flag so damaged
   tables are visible in admin and in answer warnings.

Run inside the backend container:  python scripts/backfill_accuracy_20261214.py [--apply]
Without ``--apply`` it only reports what would change.
"""

from __future__ import annotations

import argparse

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import DocumentVersion, TableRecord, Unit
from app.db.session import get_engine
from app.tables.extract import structure_flags, structure_score

settings = Settings()
factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)


def qdrant() -> object:
    from qdrant_client import QdrantClient, models

    key = settings.qdrant.api_key
    key = key.get_secret_value() if hasattr(key, "get_secret_value") else key
    client = QdrantClient(url=settings.qdrant.url, api_key=key, timeout=60)
    try:
        client.create_payload_index(
            settings.qdrant.collection_alias,
            "review_ok",
            field_schema=models.PayloadSchemaType.BOOL,
        )
    except Exception as exc:  # already exists is fine
        print("payload index:", exc)
    return client


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    client = qdrant()
    from qdrant_client import models

    with factory() as s:
        versions = s.execute(select(DocumentVersion.id, DocumentVersion.status)).all()
    hidden = 0
    for vid, status in versions:
        ok = str(getattr(status, "value", status)) == "ready"
        hidden += int(not ok)
        print(f"version {vid} status={status} review_ok={ok}")
        if args.apply:
            client.set_payload(
                settings.qdrant.collection_alias,
                payload={"review_ok": ok},
                points=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="version_id", match=models.MatchValue(value=str(vid))
                        )
                    ]
                ),
                wait=True,
            )
    print(f"{len(versions)} versions, {hidden} needs_review")

    with factory() as s:
        rows = s.scalars(select(TableRecord).order_by(TableRecord.id)).all()
        flagged = 0
        for tr in rows:
            names = [str(c.get("name", "")) for c in (tr.columns or [])]
            flags = structure_flags(names, [])
            if not flags:
                continue
            flagged += 1
            score = structure_score(flags)
            print(f"table {tr.duckdb_table} page={tr.page} flags={flags} score={score}")
            if not args.apply:
                continue
            tr.structure_flags = flags
            tr.structure_score = score
            if not tr.schema_description.startswith("WARNING:"):
                tr.schema_description = (
                    "WARNING: table structure is unreliable ("
                    + ", ".join(flags)
                    + "). Values may be misaligned; do not aggregate without checking "
                    "the original page.\n" + tr.schema_description
                )
            if tr.unit_id is not None:
                u = s.get(Unit, tr.unit_id)
                if u is not None:
                    u.quality_flags = {**(u.quality_flags or {}), "table_structure": flags}
                    u.quality_score = min(float(u.quality_score or 1.0), 0.49)
        if args.apply:
            s.commit()
        print(f"{len(rows)} tables, {flagged} structurally unreliable")
    print("applied" if args.apply else "dry run (pass --apply to write)")


if __name__ == "__main__":
    main()
