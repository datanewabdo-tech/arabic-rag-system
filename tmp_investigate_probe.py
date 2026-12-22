"""Integration probe of the bounded planner on real SSB data (read-only)."""

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.planning.planner import ToolContext, investigate
from app.services.storage import LocalStorage

s = Settings()
session = sessionmaker(bind=get_engine(s))()
ctx = ToolContext(session=session, storage=LocalStorage(s.storage_root), roles=[4], settings=s)
for q in (
    "For MMSI 636018325 show its history and events, and are there identity conflicts?",
    "Show all available SSB vessels",
    "Which vessels were near each other within 120 minutes and 500 km in the last 72 hours?",
):
    print("=" * 100)
    print("Q:", q)
    out = investigate(q, ctx)
    print(out.text()[:1500])
    print("TRACE:", out.trace.as_dict())
