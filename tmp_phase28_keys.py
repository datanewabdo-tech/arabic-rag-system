"""Source-key semantics and identity reconciliation details (read-only)."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb import inventory as INV


def main() -> int:
    s = Settings()
    session = sessionmaker(bind=get_engine(s))()
    storage = LocalStorage(s.storage_root)
    sources = INV.load_source_rows(session, [4], storage)
    out: dict[str, object] = {}
    key_stats: Counter[str] = Counter()
    examples: dict[str, list[str]] = defaultdict(list)
    mismatches: list[dict[str, str]] = []
    invalid_in_key: list[dict[str, str]] = []
    for src in sources:
        row = src["row"]
        key = row.get("vessel_key") if row.get("vessel_key") not in (None, "") else row.get("key")
        if key in (None, ""):
            key_stats["empty"] += 1
            continue
        text = str(key).strip()
        parsed = INV.parse_vessel_key(text)
        if parsed is None:
            key_stats["malformed"] += 1
            if len(examples["malformed"]) < 5:
                examples["malformed"].append(text)
            continue
        kind, value = parsed
        key_stats[f"{kind}_prefix"] += 1
        ident = INV.normalize_mmsi(value) if kind == "mmsi" else INV.normalize_imo(value)
        if ident is None or not ident.valid:
            key_stats[f"{kind}_invalid_value"] += 1
            if len(invalid_in_key) < 8:
                invalid_in_key.append({"dataset": src["dataset"], "record": src["record_id"], "key": text})
        row_mmsi = INV.normalize_mmsi(row.get("mmsi"))
        row_imo = INV.normalize_imo(row.get("imo"))
        if kind == "mmsi" and row_mmsi is not None and row_mmsi.normalized != value:
            key_stats["mmsi_key_disagrees_with_row"] += 1
            if len(mismatches) < 8:
                mismatches.append({"dataset": src["dataset"], "record": src["record_id"], "key": text, "row_mmsi": row_mmsi.normalized})
        if kind == "imo" and row_imo is not None and row_imo.normalized != value:
            key_stats["imo_key_disagrees_with_row"] += 1
            if len(mismatches) < 8:
                mismatches.append({"dataset": src["dataset"], "record": src["record_id"], "key": text, "row_imo": row_imo.normalized})
    duplicates = Counter(
        str(src["row"].get("id") or src["record_id"]) for src in sources if src["dataset"] == "tracked-vessels"
    )
    out["key_stats"] = dict(key_stats)
    out["malformed_examples"] = examples["malformed"]
    out["invalid_key_examples"] = invalid_in_key
    out["key_row_mismatch_examples"] = mismatches
    out["tracked_vessel_record_ids"] = {
        "records": len(duplicates),
        "duplicated_ids": {k: v for k, v in duplicates.items() if v > 1},
    }

    inv = INV.build_inventory(session, [4], storage)
    multi = [i for i in inv.identities.values() if len(i.datasets) > 1]
    out["multi_dataset_components"] = {
        "count": len(multi),
        "with_two_mmsi": sum(1 for i in multi if len(i.mmsi) == 2),
        "imo_only": sum(1 for i in multi if not i.mmsi and i.imo),
        "mmsi_only": sum(1 for i in multi if i.mmsi and not i.imo),
        "both": sum(1 for i in multi if i.mmsi and i.imo),
        "examples_imo_only": [i.summary() for i in multi if not i.mmsi and i.imo][:3],
    }
    out["components"] = {
        "total": len(inv.identities),
        "confirmed": sum(1 for i in inv.identities.values() if i.status == "CONFIRMED_IDENTIFIER"),
        "conflict": sum(1 for i in inv.identities.values() if i.status == "IDENTITY_CONFLICT"),
        "with_mmsi": sum(1 for i in inv.identities.values() if i.mmsi),
        "imo_only": sum(1 for i in inv.identities.values() if not i.mmsi and i.imo),
        "mmsi_only": sum(1 for i in inv.identities.values() if i.mmsi and not i.imo),
        "both": sum(1 for i in inv.identities.values() if i.mmsi and i.imo),
    }
    out["ambiguous_names"] = {n: sorted(v) for n, v in inv.name_index.items() if len(v) > 1}
    # invalid identifiers are retained but never joined
    inval = [o for o in inv.observations if o.flags]
    out["observations_with_invalid_flags"] = {
        "rows": len(inval),
        "flag_counts": dict(Counter(f for o in inval for f in o.flags)),
        "joined_to_identity": sum(1 for o in inval if o.identity_id),
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
