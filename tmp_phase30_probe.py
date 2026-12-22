"""Arabic normalization and identifier-resolution probes (read-only)."""

from __future__ import annotations

import json

from sqlalchemy.orm import sessionmaker

from app.core.arabic import normalize_arabic, search_tokens
from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import _find_vessel, _vessels, load_ssb_tables

SAMPLES = [
    "أحمد",
    "احمد",
    "إسماعيل",
    "آمنة",
    "مُحَمَّد",
    "مـحـمـد",
    "١٢٣٤",
    "IMO ٩١٦٢٦٤٣",
    "MSC LEA II",
    "سفينة MSC 636018325",
    "٠٦٣٦٠١٨٣٢٥",
]
out: dict[str, object] = {
    "normalize": {s: {"normalized": normalize_arabic(s), "tokens": search_tokens(s)} for s in SAMPLES}
}
s = Settings()
session = sessionmaker(bind=get_engine(s))()
vessels = _vessels(load_ssb_tables(session, [4], LocalStorage(s.storage_root)))
cases = {}
for q in ("MMSI 636018325", "IMO 9162643", "MSC LEA II", "IMO 1234570", "MMSI 123456789", "SEAPEAK CREOLE"):
    v, cands = _find_vessel(q, vessels)
    cases[q] = {
        "resolved": None
        if v is None
        else {"name": v.name, "key": v.key, "mmsi": v.mmsi, "imo": v.imo},
        "candidates": [c.name for c in cands],
    }
out["identifiers"] = cases
print(json.dumps(out, ensure_ascii=False, indent=1))
