"""Post-grant verification through the application's own table authorization."""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.generation.table_sql import permitted_tables
from app.services.storage import LocalStorage
from app.ssb.query import load_ssb_tables

ROLES = ("super_admin", "admin", "chat_user", "ssb", "auditor")

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)
out = {}
for name in ROLES:
    role = session.scalar(select(Role).where(Role.name == name))
    tables = load_ssb_tables(session, [role.id], storage)
    permitted = permitted_tables(session, [role.id])
    out[name] = {
        "load_ssb_tables": {k: len(v["rows"]) for k, v in sorted(tables.items())},
        "permitted_tables_count": len(permitted),
        "permitted_table_names": sorted(t.name for t in permitted)[:12],
    }
print(json.dumps(out, ensure_ascii=False, indent=1))
