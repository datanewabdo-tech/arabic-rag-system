"""Read-only inventory of the SSB RAG sample directory.

Counts every JSONL/CSV/GeoJSON file, verifies record identity against the
canonical ``documents.jsonl`` and profiles the AIS fixes. Writes nothing.

    python eval/ssb/sample_inventory.py ["D:\\Rag project\\CHINA\\SSB-RAG-Sample"]
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

DEFAULT = Path(r"D:\Rag project\CHINA\SSB-RAG-Sample")


def load_documents(root: Path) -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    with (root / "documents.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                d = json.loads(line)
                docs[d["id"]] = d
    return docs


def compare_jsonl(path: Path, docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    rows = same = differ = missing = no_envelope = 0
    extra_keys: Counter[str] = Counter()
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rows += 1
            d = json.loads(line)
            if not {"id", "text", "metadata"} <= set(d):
                no_envelope += 1
                continue
            base = docs.get(d["id"])
            if base is None:
                missing += 1
                extra_keys.update(k for k in d["metadata"] if k not in {})
            elif base.get("text") == d.get("text") and base.get("metadata") == d.get("metadata"):
                same += 1
            else:
                differ += 1
    return {
        "rows": rows,
        "identical_to_documents": same,
        "differ": differ,
        "not_in_documents": missing,
        "no_envelope": no_envelope,
    }


def profile_fixes(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    per_vessel = Counter(r["vessel_key"] for r in rows)
    per_mmsi = Counter(r["mmsi"] for r in rows)
    by_month = Counter((r["at"] or "")[:7] for r in rows)
    ats = sorted(r["at"] for r in rows if r["at"])
    sog = [float(r["sog"]) for r in rows if r["sog"] not in ("", None)]
    return {
        "rows": len(rows),
        "vessels_by_key": len(per_vessel),
        "vessels_by_mmsi": len(per_mmsi),
        "first_at": ats[0] if ats else None,
        "last_at": ats[-1] if ats else None,
        "by_month": dict(sorted(by_month.items())),
        "fixes_per_vessel_top": per_vessel.most_common(8),
        "fixes_per_vessel_bottom": per_vessel.most_common()[-8:],
        "vessels_with_sog": len(sog),
    }


def geojson_count(path: Path) -> dict[str, Any]:
    d = json.loads(path.read_text(encoding="utf-8"))
    feats = d.get("features") or []
    prop_keys: Counter[str] = Counter()
    for f in feats[:500]:
        prop_keys.update((f.get("properties") or {}).keys())
    return {
        "features": len(feats),
        "geometry_types": sorted({(f.get("geometry") or {}).get("type") for f in feats}),
        "property_keys_seen": sorted(prop_keys)[:20],
    }


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    docs = load_documents(root)
    print(f"documents.jsonl: {len(docs)} records")
    kinds = Counter(
        (d["metadata"].get("collection"), d["metadata"].get("kind")) for d in docs.values()
    )
    print("by collection/kind:")
    for (coll, kind), n in kinds.most_common():
        print(f"  {coll}/{kind}: {n}")
    langs = Counter()
    for d in docs.values():
        t = d.get("text") or ""
        ar = sum("\u0600" <= ch <= "\u06ff" for ch in t)
        en = sum(ch.isascii() and ch.isalpha() for ch in t)
        langs["ar" if ar > en else "en" if en > ar else "mixed/none"] += 1
    print("text language:", dict(langs))
    geolocated = sum(1 for d in docs.values() if d["metadata"].get("lat") is not None)
    print("geolocated documents:", geolocated)
    print()
    for p in sorted(root.rglob("*.jsonl")):
        if p.name == "documents.jsonl":
            continue
        r = compare_jsonl(p, docs)
        print(f"{p.relative_to(root)}: {r}")
    print()
    for p in sorted(root.rglob("*.geojson")):
        print(f"{p.relative_to(root)}: {geojson_count(p)}")
    print()
    fixes = profile_fixes(root / "vessels" / "fixes.csv")
    for k, v in fixes.items():
        print(f"fixes.csv {k}: {v}")
    with (root / "locations.csv").open(encoding="utf-8") as fh:
        locs = list(csv.DictReader(fh))
    print(f"locations.csv rows: {len(locs)} columns: {list(locs[0]) if locs else []}")
    print()
    for p in (
        sorted(root.rglob("*.docx")) + sorted(root.rglob("*.pdf")) + sorted(root.rglob("*.txt"))
    ):
        print(f"report: {p.relative_to(root)} ({p.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
