from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine

QUESTIONS = [
    "How many vessels are represented in the AIS fixes dataset?",
    "How many distinct MMSI identifiers exist in AIS fixes?",
    "How many distinct vessel keys exist in AIS fixes?",
    "How many records exist in the tracked-vessels dataset?",
    "How many distinct MMSI identifiers exist in tracked-vessels?",
    "How many distinct IMO identifiers exist in tracked-vessels?",
    "How many AIS fixes are within latitude 9-11 and longitude 19-21?",
    "How many AIS fixes are inside the bounding box latitude 9 to 11 and longitude 19 to 21?",
    "Which vessels have the most complete movement histories?",
    "Which vessels have the least complete AIS coverage?",
    "Which vessels have the largest observation gaps?",
    "Show the movement history of MSC LEA II.",
    "What was its first recorded AIS position?",
    "What was its last recorded AIS position?",
    "Which possible associations exist between ship-sighting names and tracked vessels?",
    "Which associations are confirmed through exact MMSI identifiers?",
    "Which associations are based only on vessel names?",
    "Can two vessels with similar names be assumed to be the same vessel?",
    "Which vessels have recorded positions near latitude 31.9 and longitude 34.4?",
    "كم عدد السفن الموجودة في مجموعة بيانات AIS fixes؟",
    "كم عدد معرفات MMSI الفريدة؟",
    "اعرض سجل تحركات السفينة MSC LEA II.",
    "ما أول وآخر موقع مسجل للسفينة MSC LEA II؟",
    "كم عدد فجوات AIS التي تزيد عن ست ساعات؟",
    "كم عدد نقاط AIS الموجودة ضمن خمسة كيلومترات من الإحداثيات 31.9 و34.4؟",
]
settings = Settings()
pipeline = production_services(settings).pipeline()
factory = sessionmaker(bind=get_engine(settings))
with factory() as s:
    role = s.scalar(select(Role).where(Role.name == "chat_user"))
    rid = role.id
for q in QUESTIONS:
    try:
        ans = pipeline.answer(q, [rid])
        text = (ans.text or "").replace("\n", " ")[:350]
        print("Q:", q)
        print("  route=", ans.route, "not_found=", ans.not_found)
        print("  ", text)
    except Exception as e:
        print("Q:", q)
        print("  ERROR", e)
