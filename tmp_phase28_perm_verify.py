"""Verify structured-table permission enforcement of the inventory (read-only)."""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV
from app.ssb.query import load_ssb_tables

ROLES = ("super_admin", "admin", "chat_user", "ssb", "auditor")


def main() -> int:
    s = Settings()
    session = sessionmaker(bind=get_engine(s))()
    storage = LocalStorage(s.storage_root)
    out = {}
    for role_name in ROLES:
        role = session.scalar(select(Role).where(Role.name == role_name))
        rid = role.id
        legacy = load_ssb_tables(session, [rid], storage)
        sources = INV.load_source_rows(session, [rid], storage)
        inv = INV.build_inventory(session, [rid], storage)
        stats = inv.stats()
        out[role_name] = {
            "role_id": rid,
            "load_ssb_tables": {k: len(v["rows"]) for k, v in sorted(legacy.items())},
            "load_ssb_tables_total_rows": sum(len(v["rows"]) for v in legacy.values()),
            "inventory_sources": {
                d: sum(1 for x in sources if x["dataset"] == d)
                for d in sorted({x["dataset"] for x in sources})
            },
            "inventory_datasets": len(inv.datasets_seen),
            "inventory_identities": stats["identities"],
            "inventory_mmsi": stats["mmsi"]["distinct"],
            "name_only_rows": stats["name_only_rows"],
            "export_mmsi_rows": len(INV.export_rows(inv, "mmsi")),
            "export_identity_rows": len(INV.export_rows(inv, "identities")),
        }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
