"""Dump the live SSB dataset inventory (read-only)."""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.ssb.query import dataset_inventory


def main() -> int:
    s = Settings()
    session = sessionmaker(bind=get_engine(s))()
    for role_id, label in ((4, "chat_user"), (2, "admin"), (6, "ssb")):
        entries = dataset_inventory(session, [role_id])
        print(f"## {label}: {len(entries)} entries")
        if label != "chat_user":
            continue
        for e in entries:
            print(
                "|".join(
                    str(e.get(k))
                    for k in (
                        "dataset_id",
                        "ingestion_status",
                        "available_count",
                        "source_total",
                        "ingested_count",
                        "canonical_or_derived",
                        "duplicate_of",
                    )
                )
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
