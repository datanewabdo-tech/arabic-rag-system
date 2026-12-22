"""What the inventory would contain if the loader used the caller's raw roles.

Runs the real loader/engine with ``ssb_role_ids`` replaced by the identity
function - i.e. exactly the proposed one-line correction - without changing the
source file.
"""

from __future__ import annotations

import json

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV

INV.ssb_role_ids = lambda session, roles: list(roles)  # proposed correction, in memory

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)
out = {}
for rid, name in ((1, "super_admin"), (2, "admin"), (4, "chat_user"), (6, "ssb")):
    sources = INV.load_source_rows(session, [rid], storage)
    inv = INV.Inventory(records_examined=len(sources))
    for src in sources:
        obs = INV.extract_observation(src)
        if obs is None:
            inv.rows_without_vessel_fields += 1
            inv.datasets_seen[src["dataset"]] = inv.datasets_seen.get(src["dataset"], 0) + 1
            continue
        inv.datasets_seen[src["dataset"]] = inv.datasets_seen.get(src["dataset"], 0) + 1
        INV.observe(inv, obs)
    INV.assemble(inv)
    st = inv.stats()
    out[name] = {
        "rows": len(sources),
        "datasets": sorted(inv.datasets_seen),
        "identities": st["identities"],
        "mmsi": st["mmsi"]["distinct"],
        "name_only": st["name_only_rows"],
    }
print(json.dumps(out, ensure_ascii=False, indent=1))
