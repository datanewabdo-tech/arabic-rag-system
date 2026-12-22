from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import compute

s = Settings()
session = sessionmaker(bind=get_engine(s))()
r = compute(
    "Which vessels were near each other within 120 minutes and 500 km in the last 72 hours?",
    "en",
    [4],
    session,
    LocalStorage(s.storage_root),
)
print(r.text if r else "none")
