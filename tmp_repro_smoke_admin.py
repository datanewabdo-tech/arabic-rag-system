"""Reproduce smoke questions as super_admin (the role that ran the smoke tests)."""

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine

QUESTIONS = [
    "How many distinct MMSI identifiers are in the AIS fixes?",
    "How many vessels are represented in the AIS fixes?",
    "Show me the movement history of vessel MSC LEA II during December 2026.",
    "What are the first and last recorded AIS positions of MSC LEA II?",
    "How many AIS gaps exceeding six hours were recorded for MSC LEA II?",
    "Which vessels were recorded within 5 km of 31.9, 34.4?",
    "Which events can be associated with MSC LEA II?",
    "What data is available for MSC LEA II?",
    "كم عدد نقاط AIS المسجلة للسفينة MSC LEA II؟",
    "اعرض سجل حركة السفينة MSC LEA II في ديسمبر 2026.",
]
settings = Settings()
pipeline = production_services(settings).pipeline()
factory = sessionmaker(bind=get_engine(settings))
with factory() as s:
    chat = s.scalar(select(Role).where(Role.name == "super_admin"))
    role_id = chat.id
for q in QUESTIONS:
    ans = pipeline.answer(q, [role_id])
    print("=" * 30, q)
    print("route:", ans.route, "| not_found:", ans.not_found)
    print("text:", (ans.text or "")[:700])
    print("sources:", [f"[{x.n}] {x.file_name} {x.label()}" for x in ans.sources][:4])
