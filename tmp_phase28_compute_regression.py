"""Deterministic-layer regression: compute() output for a dataset, no LLM, read-only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import compute

path = Path(sys.argv[1])
items = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
s = Settings()
session = sessionmaker(bind=get_engine(s))()
storage = LocalStorage(s.storage_root)
out = []
for item in items:
    lang = item.get("lang") or item.get("language") or "en"
    r = compute(item["question"], lang, [4], session, storage)
    out.append(
        {
            "id": item["id"],
            "result": None
            if r is None
            else {"text": r.text, "sql": r.sql, "source": r.source_file},
        }
    )
print(json.dumps(out, ensure_ascii=False, indent=1))
