from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.ssb import query as Q

settings = Settings()
factory = sessionmaker(bind=get_engine(settings))
with factory() as s:
    role = s.scalar(select(Role).where(Role.name == "chat_user"))
    roles = [role.id]
    storage = production_services(settings).storage
    tables = Q.load_ssb_tables(s, roles, storage)
    vessels = Q._vessels(tables)
    for q in [
        "Show the movement history of MSC LEA II.",
        "What was its first recorded AIS position?",
        "What was its last recorded AIS position?",
        "How many AIS gaps exceeding six hours were recorded for MSC LEA II?",
        "Which events can be associated with MSC LEA II?",
        "What data is available for MSC LEA II?",
        "How many vessels are represented in the AIS fixes dataset?",
        "How many records exist in the tracked-vessels dataset?",
        "Which vessels have the most complete movement histories?",
        "Which possible associations exist between ship-sighting names and tracked vessels?",
        "Which associations are confirmed through exact MMSI identifiers?",
        "How many AIS fixes are within latitude 9-11 and longitude 19-21?",
        "Which vessels have recorded positions near latitude 31.9 and longitude 34.4?",
    ]:
        intent = Q._intent(q)
        v, cands = Q._find_vessel(q, vessels)
        print("Q:", q)
        print(" intent=", intent, " vessel=", (v.name if v else None), "cands=", len(cands), "stats=", bool(Q._STATS_INTENT.search(q)))
        r = Q.compute(q, "en", roles, s, storage)
        print(" compute_none=", r is None)
        if r:
            print("  text=", r.text[:140].replace("\n", " "))
