"""Vessel-profile verification from actual source data (read-only)."""

from __future__ import annotations

import json
from collections import Counter

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV
from app.ssb import structured as S
from app.ssb.query import _find_vessel, _vessels, load_ssb_tables

s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)
tables = load_ssb_tables(session, [4], storage)
vessels = _vessels(tables)
fixes = S.parse_fixes(tables["fixes"]["rows"])
events = tables["events"]["rows"]
inv = INV.build_inventory(session, [4], storage)
out: dict[str, object] = {}

lea, cands = _find_vessel("MSC LEA II", vessels)
assert lea is not None and len(cands) == 1
own_fixes = S.ordered([f for f in fixes if f.vessel_key == lea.key])
own_events = sorted(
    [e for e in events if str(e.get("vessel_key")) == lea.key],
    key=lambda e: str(e.get("occurred_at") or ""),
)
tv = next(r for r in tables["vessels"]["rows"] if str(r.get("key")) == lea.key)
dest_events = [e for e in own_events if e.get("kind") == "dest_changed"]
out["msc_lea_ii"] = {
    "identity": inv.identities.get(f"mmsi:{lea.mmsi}").summary() if lea.mmsi else None,
    "mmsi": lea.mmsi,
    "imo": lea.imo,
    "current_observation": {
        "source": "tracked-vessels.csv",
        "position_at": tv.get("position_at"),
        "last_seen_at": tv.get("last_seen_at"),
        "lat": tv.get("lat"),
        "lon": tv.get("lon"),
        "destination": tv.get("destination"),
        "origin_name": tv.get("origin_name"),
        "eta": tv.get("eta"),
    },
    "historical_ais": {
        "source": "fixes.csv",
        "fixes": len(own_fixes),
        "first": str(S.time_span(own_fixes)["first"]),
        "last": str(S.time_span(own_fixes)["last"]),
        "last_lat": own_fixes[-1].lat,
        "last_lon": own_fixes[-1].lon,
        "track_km": S.distance_summary(own_fixes)["track_km"],
    },
    "event_destinations": [
        {"at": e.get("occurred_at"), "destination": (json.loads(e["meta"]) if e.get("meta") else {}).get("destination")}
        for e in dest_events
    ],
    "latest_destination_is_newest_record": bool(
        dest_events and str(tv.get("position_at") or "") >= max(str(e.get("occurred_at")) for e in dest_events)
    ),
    "events": {
        "total": len(own_events),
        "kinds": dict(Counter(str(e.get("kind")) for e in own_events)),
        "chronological": [str(e.get("occurred_at")) for e in own_events]
        == sorted(str(e.get("occurred_at")) for e in own_events),
    },
    "datasets": sorted(
        {o.dataset for o in inv.observations if o.identity_id == f"mmsi:{lea.mmsi}"}
    ),
    "unrelated_fixes": sum(1 for f in own_fixes if f.vessel_key != lea.key),
    "unrelated_events": sum(1 for e in own_events if str(e.get("vessel_key")) != lea.key),
}

# several datasets
kan, _ = _find_vessel("JW KANCHANA", vessels)
out["jw_kanchana"] = {
    "mmsi": kan.mmsi if kan else None,
    "datasets": sorted(
        {o.dataset for o in inv.observations if o.identity_id == f"mmsi:{kan.mmsi}"}
    )
    if kan
    else [],
}

# multiple historical destinations
c = Counter(str(e.get("vessel_key")) for e in events if e.get("kind") == "dest_changed")
top_key, top_n = c.most_common(1)[0]
top_vessel = next((v for v in vessels if v.key == top_key), None)
dests = [
    (str(e.get("occurred_at")), (json.loads(e["meta"]) if e.get("meta") else {}).get("destination"))
    for e in events
    if str(e.get("vessel_key")) == top_key and e.get("kind") == "dest_changed"
]
out["multiple_destinations"] = {
    "mmsi": top_key,
    "name": top_vessel.name if top_vessel else None,
    "dest_changed": top_n,
    "destinations": sorted(dests),
    "distinct": len({d for _, d in dests if d}),
}

# conflicting identifiers
conf = [i for i in inv.identities.values() if i.status == "IDENTITY_CONFLICT"]
out["conflicting_identity"] = conf[0].summary() if conf else None

# ambiguous name
amb_name, amb_ids = next((n, ids) for n, ids in sorted(inv.name_index.items()) if len(ids) > 1)
out["ambiguous_name"] = {"name": amb_name, "candidates": sorted(amb_ids), "count": len(amb_ids)}

# name-only sighting
sighting = next(
    o for o in inv.observations if o.dataset == "ship-sightings" and o.classification == "NAME_ONLY_MENTION"
)
out["name_only_sighting"] = {
    "name": sighting.name_original,
    "classification": sighting.classification,
    "identity_id": sighting.identity_id,
}
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
