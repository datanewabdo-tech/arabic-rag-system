"""Read-only context dump for building the 100-question production set.

Prints SSB document keys/names, the dataset inventory answer, and independently
computed per-vessel fix statistics for the vessels named in the example
question file. Nothing is written to the database.
"""

from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.ssb import structured as S
from app.ssb.query import _vessels, dataset_inventory, load_ssb_tables

NAMED = ("MSC LEA II", "SEAPEAK CREOLE", "JW KANCHANA", "MAERSK KARACHI")


def main() -> int:
    settings = Settings()
    services = production_services(settings)
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as session:
        docs = session.execute(
            text(
                "SELECT d.document_key, dv.file_name FROM documents d "
                "JOIN document_versions dv ON dv.document_id = d.id AND dv.is_latest "
                "WHERE d.document_key LIKE :prefix AND d.deleted_at IS NULL "
                "ORDER BY d.document_key"
            ),
            {"prefix": "ssb:%"},
        ).all()
        chat = session.scalar(text("SELECT id FROM roles WHERE name = 'chat_user'"))
        entries = dataset_inventory(session, [int(chat)])
        tables = load_ssb_tables(session, [int(chat)], services.storage)
        fixes = S.parse_fixes(tables["fixes"]["rows"])
        vessels = _vessels(tables)
        per: dict[str, object] = {}
        for name in NAMED:
            match = [v for v in vessels if (v.name or "").upper() == name]
            if not match:
                per[name] = {"found": False}
                continue
            v = match[0]
            own = [f for f in fixes if f.vessel_key == v.key]
            span = S.time_span(own)
            dist = S.distance_summary(own)
            gaps = S.detect_gaps(own, threshold_minutes=360)
            per[name] = {
                "found": True,
                "key": v.key,
                "mmsi": v.mmsi,
                "imo": v.imo,
                "fixes": len(own),
                "first": str(span["first"]),
                "last": str(span["last"]),
                "track_km": dist["track_km"],
                "straight_km": dist["straight_km"],
                "gaps_over_6h": len(gaps),
            }
        print(json.dumps({"documents": docs, "inventory": entries, "vessels": per}, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
