"""Phase 2.7 live validation: SSB document/file access per real role.

Runs against the deployed stack with the real role rows, permissions,
documents, Qdrant collection and models. Nothing is written.

For each role it reports:
* documents/files reachable through ``can_see`` (the endpoint rule),
  including the non-SSB restricted document;
* SSB points reachable through the real Qdrant permission filter;
* a real English and Arabic retrieval;
* the SSB dataset inventory.

Account note: production users hold super_admin (admin, admin1), chat_user
(abdelrahman) and ssb (ssb). No user holds the admin role, so the admin probe
uses the real admin role row and its real permissions with a synthetic user
id (document-owner matching cannot matter: SSB documents have created_by NULL).
"""

from __future__ import annotations

import json
import uuid

from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import CurrentUser
from app.api.documents import can_see
from app.api.services import production_services
from app.core.corpus import SSB
from app.core.settings import Settings
from app.db.models import Document, DocumentVersion, Role, User
from app.db.session import get_engine
from app.retrieval.search import permission_filter
from app.services.rbac import role_permissions, ssb_role_ids
from app.ssb.query import dataset_inventory

ROLES = ("super_admin", "admin", "chat_user", "ssb", "auditor")
EN_Q = "How many AIS fixes are recorded for MSC LEA II?"
AR_Q = "كم عدد نقاط AIS المسجلة للسفينة MSC LEA II؟"


def main() -> int:
    s = Settings()
    services = production_services(s)
    pipeline = services.pipeline()
    factory = sessionmaker(bind=get_engine(s))
    qdrant = QdrantClient(url=s.qdrant.url, api_key=s.qdrant.api_key.get_secret_value() or None)
    out: dict[str, object] = {}
    with factory() as session:
        ssb_docs = list(
            session.scalars(
                select(Document).where(
                    Document.document_key.like("ssb:%"), Document.deleted_at.is_(None)
                )
            )
        )
        restricted = session.scalar(
            select(Document)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(DocumentVersion.file_name.like("%restructuring_plan_2027%"))
        )
        chat_role = session.scalar(select(Role).where(Role.name == "chat_user"))
        inv_chat = dataset_inventory(session, [chat_role.id]) if chat_role else []
        for name in ROLES:
            role = session.scalar(select(Role).where(Role.name == name))
            if role is None:
                out[name] = {"error": "role not found"}
                continue
            account = session.scalar(
                select(User)
                .join(User.roles)
                .where(Role.id == role.id)
                .order_by(User.username)
                .limit(1)
            )
            if account is None:
                user = User(id=uuid.uuid4(), username=f"<no-account:{name}>", password_hash="x")
                account_note = "no production account holds this role; real role row used"
            else:
                user = account
                account_note = f"account {account.username}"
            cu = CurrentUser(user, set(role_permissions(session, role.id)), [role.id])
            visible = sum(1 for d in ssb_docs if can_see(cu, d))
            inventory = dataset_inventory(session, [role.id])
            eff = ssb_role_ids(session, [role.id])
            flt = permission_filter(eff, corpus=SSB)
            points = qdrant.count(s.qdrant.collection, count_filter=flt, exact=True).count
            en = pipeline.retriever.search(EN_Q, [role.id], top_k=5, corpus=SSB)
            ar = pipeline.retriever.search(AR_Q, [role.id], top_k=5, corpus=SSB)
            out[name] = {
                "account": account_note,
                "permissions": sorted(cu.permissions & {"view_all_ssb_documents", "view_all_documents_admin"}),
                "effective_ssb_roles": eff,
                "ssb_documents_visible_by_endpoint_rule": visible,
                "ssb_documents_total": len(ssb_docs),
                "ssb_points_reachable_by_filter": points,
                "inventory_entries": len(inventory),
                "inventory_matches_chat_user": inventory == inv_chat,
                "retrieval_en_hits": len(en.hits),
                "retrieval_ar_hits": len(ar.hits),
                "retrieval_en_sources": sorted({h.file_name for h in en.hits})[:5],
                "retrieval_ar_sources": sorted({h.file_name for h in ar.hits})[:5],
                "restricted_document": restricted.title if restricted else None,
                "restricted_document_visible": bool(restricted and can_see(cu, restricted)),
            }
            print(name, json.dumps(out[name], ensure_ascii=False), flush=True)
    print("RESULT " + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
