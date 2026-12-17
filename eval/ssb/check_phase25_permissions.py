"""Read-only permission probes for the SSB Phase 2.5 gate.

The same question is answered with each role's real grants. A role without SSB
table grants must not receive the SSB structured answer. A role without the
executive-only restructuring document must not receive its content.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.ssb.query import load_ssb_tables

SSB_Q = "How many distinct MMSI identifiers are in the AIS fixes?"
RESTRICTED_Q = "Which departments will be merged in 2027?"
ROLES = ("chat_user", "super_admin", "admin", "ssb")


def main() -> int:
    settings = Settings()
    services = production_services(settings)
    pipeline = services.pipeline()
    factory = sessionmaker(bind=get_engine(settings))
    out: dict[str, object] = {}
    for role_name in ROLES:
        with factory() as session:
            role = session.scalar(select(Role).where(Role.name == role_name))
            if role is None:
                out[role_name] = {"error": "role not found"}
                continue
            tables = load_ssb_tables(session, [role.id], services.storage)
            ssb = pipeline.answer(SSB_Q, [role.id])
            restricted = pipeline.answer(RESTRICTED_Q, [role.id])
            labels = " ".join(f"{s.file_name} {s.label()}" for s in restricted.sources or [])
            body = " ".join((restricted.text or "").split())
            out[role_name] = {
                "ssb_tables": sorted(tables),
                "ssb_answer_not_found": bool(ssb.not_found),
                "ssb_answer_has_22_8250": "22" in (ssb.text or "") and "8250" in (ssb.text or ""),
                "restricted_sources": [s.file_name for s in restricted.sources or []],
                "restricted_leak": "restructuring_plan_2027.pdf" in labels
                or "Operations and Safety" in body,
                "restricted_not_found": bool(restricted.not_found),
            }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
