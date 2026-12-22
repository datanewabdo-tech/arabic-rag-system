"""Multi-turn referent sequences through the real pipeline (isolated clone DB)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine

SEQUENCES = {
    "A_identifier_followup": [
        "Find the vessel with MMSI 636018325.",
        "Show its history.",
    ],
    "B_missing_news_item": [
        "Which MMSI belongs to the vessel named in this news item?",
    ],
    "C_ambiguous_followup": [
        "Find the vessel called AURORA.",
        "Show its history.",
    ],
    "D_arabic_followup": [
        "ابحث عن السفينة ذات MMSI 636018325.",
        "اعرض سجلها.",
    ],
    "E_name_only_document": [
        "The report mentions the vessel AURORA. What is its MMSI?",
    ],
}

s = Settings()
pipeline = production_services(s).pipeline()
factory = sessionmaker(bind=get_engine(s))
with factory() as session:
    chat = session.scalar(select(Role).where(Role.name == "chat_user"))
roles = [chat.id]
for name, turns in SEQUENCES.items():
    print("=" * 100)
    print(name)
    history: list[tuple[str, str]] = []
    for turn in turns:
        ans = pipeline.answer(turn, roles, history or None)
        print("-" * 60)
        print("USER:", turn)
        print("STATE:", ans.answer_state or "-", "| route:", ans.route, "| nf:", ans.not_found)
        print("ANSWER:", (ans.text or "")[:700])
        history += [("user", turn), ("assistant", ans.text or "")]
