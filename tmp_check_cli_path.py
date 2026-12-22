from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.generation.pipeline import QueryPipeline
from app.retrieval.build import build_retriever, role_ids_for
from app.services.storage import LocalStorage

s = Settings()
roles = role_ids_for(s, ["chat_user"])
print("roles:", roles)
p = QueryPipeline(s, build_retriever(s), sessionmaker(bind=get_engine(s)), LocalStorage(s.storage_root))
q = "Show all available SSB vessels"
print("route decision:", p._route(q))
a = p.answer(q, roles)
print("ANSWER ROUTE:", a.route)
print((a.text or "")[:400])
