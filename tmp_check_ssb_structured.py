from app.api.services import production_services
from app.core.settings import Settings

p = production_services(Settings()).pipeline()
q = "Show all available SSB vessels"
ans = p._ssb_structured(q, q, "en", [4], route="metadata")
print("ROUTE HINT:", p._route(q))
print("RESULT:", None if ans is None else ans.text[:500])
