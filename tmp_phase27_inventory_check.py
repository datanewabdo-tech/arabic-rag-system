from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.ssb.query import dataset_inventory

s = Settings()
session = sessionmaker(bind=get_engine(s))()
chat = dataset_inventory(session, [4])
for rid in (1, 2, 4, 6, 5):
    inv = dataset_inventory(session, [rid])
    print(rid, "entries=", len(inv), "equals_chat=", inv == chat)
print("chat ingested total=", sum(e.get("ingested_count") or 0 for e in chat))
