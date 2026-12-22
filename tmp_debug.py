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
    tables = Q.load_ssb_tables(s, [role.id], production_services(settings).storage)
    fixes = Q._fixes(tables)
    vessels = Q._vessels(tables)
    q = "Show the movement history of MSC LEA II."
    print("intent=", Q._intent(q))
    print("stats_intent=", bool(Q._STATS_INTENT.search(q)))
    v, candidates = Q._find_vessel(q, vessels)
    print("vessel=", v.name if v else None, "candidates=", [x.name for x in candidates])
    start, end, label, clar = Q._period(q, fixes)
    print("period=", label, clar)
    r = Q.compute(q, "en", [role.id], s, production_services(settings).storage)
    print("compute result None?", r is None)
    if r:
        print(r.text[:300])
