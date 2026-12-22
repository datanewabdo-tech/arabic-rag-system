from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import compute

s = Settings()
session = sessionmaker(bind=get_engine(s))()
r = compute("Show all available SSB vessels", "en", [4], session, LocalStorage(s.storage_root))
print("RESULT:", None if r is None else r.text[:700])
