from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.ssb.query import load_ssb_tables

settings = Settings()
factory = sessionmaker(bind=get_engine(settings))
for role_name in ["chat_user", "super_admin", "ssb"]:
    with factory() as s:
        role = s.scalar(select(Role).where(Role.name == role_name))
        rid = role.id
        tables = load_ssb_tables(s, [rid], production_services(settings).storage)
        print(role_name, "rid=", rid, "tables=", list(tables.keys()))
        for k, v in tables.items():
            print("  ", k, len(v))
