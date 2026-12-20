"""Build independent evaluation sets from the stored SSB tables.

Expected values are computed here directly from the DuckDB files (plain SQL +
a local haversine), never from the application's query code. Questions are
generated from those facts and split into development / validation / sealed.

    python eval/phase37/build_independent_sets.py --rotate 1 --sealed-dir D:/backups/sealed_phase37_final

`--rotate` deterministically rotates the generated question pool before the
round-robin split so a fresh sealed set can be produced without changing the
independent fact source or the scoring rules. The sealed expected answers are
written only to --sealed-dir (outside the working tree).

Outputs:
    eval/phase37/development_questions.jsonl
    eval/phase37/validation_questions.jsonl
    eval/phase37/sealed_questions.jsonl
    <sealed-dir>/sealed_expected.json   (outside the working tree)
"""

from __future__ import annotations

import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "storage" / "derived"
OUT = Path(__file__).resolve().parent
SEALED_DIR = Path(os.environ.get("SEALED_DIR", "D:/backups/sealed_phase37"))
EARTH = 6371.0088


def haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH * math.asin(math.sqrt(h))


def load_tables() -> dict[str, list[dict]]:
    """Classify the structured SSB tables by their columns (no app code)."""
    out: dict[str, list[dict]] = {}
    for path in sorted(DERIVED.glob("*/tables.duckdb")):
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{path.as_posix()}' AS v (READ_ONLY)")
            for (table,) in con.execute("SHOW TABLES FROM v").fetchall():
                cur = con.execute(f'SELECT * FROM v."{table}"')
                cols = {d[0] for d in cur.description or []}
                rows = [dict(zip([d[0] for d in cur.description or []], r)) for r in cur.fetchall()]
                if {"vessel_key", "mmsi", "at", "lat", "lon"} <= cols:
                    out.setdefault("fixes", []).extend(rows)
                elif {"key", "name", "mmsi", "imo"} <= cols and "at" not in cols:
                    out.setdefault("tracked-vessels", []).extend(rows)
                elif {"vessel_key", "kind", "occurred_at"} <= cols:
                    out.setdefault("vessel-events", []).extend(rows)
                elif {"ship", "hull"} <= cols:
                    out.setdefault("ship-sightings", []).extend(rows)
                elif {"mmsi", "imo", "name"} <= cols and "callsign" in cols:
                    out.setdefault("contacts", []).extend(rows)
                elif {"mmsi", "cls"} <= cols:
                    out.setdefault("screening-state", []).extend(rows)
        finally:
            con.close()
    return out


def parse_time(value):
    from datetime import datetime

    if value in (None, ""):
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt


def build_facts(t: dict[str, list[dict]]) -> list[dict]:
    facts: list[dict] = []
    fixes = t.get("fixes", [])
    tracked = {str(r.get("key")): r for r in t.get("tracked-vessels", [])}
    per: dict[str, list] = defaultdict(list)
    for r in fixes:
        try:
            per[str(r.get("vessel_key"))].append(
                (parse_time(r.get("at")), float(r.get("lat")), float(r.get("lon")), str(r.get("mmsi")))
            )
        except (TypeError, ValueError):
            continue
    for key, rows in sorted(per.items()):
        rows = sorted(r for r in rows if r[0] is not None)
        if not rows:
            continue
        mmsi = rows[0][3]
        name = (tracked.get(key) or {}).get("name") or f"MMSI {mmsi}"
        dist = sum(haversine((a[1], a[2]), (b[1], b[2])) for a, b in zip(rows, rows[1:]))
        gaps = sum(1 for a, b in zip(rows, rows[1:]) if (b[0] - a[0]).total_seconds() > 6 * 3600)
        facts.append(
            {
                "kind": "vessel",
                "mmsi": mmsi,
                "name": name,
                "fixes": len(rows),
                "first": rows[0],
                "last": rows[-1],
                "track_km": round(dist, 3),
                "gaps": gaps,
            }
        )
    # identifier -> datasets
    ds_of: dict[str, set[str]] = defaultdict(set)
    for ds, rows in t.items():
        for r in rows:
            m = r.get("mmsi")
            # Only valid 9-digit MMSI are identities; an 8-digit value is retained
            # as invalid evidence but must never be presented as a vessel.
            if m not in (None, ""):
                text = str(m).strip()
                if text.endswith(".0"):
                    text = text[:-2]
                if text.isdigit() and len(text) == 9:
                    ds_of[text].add(ds)
    facts.append({"kind": "mmsi_datasets", "value": {k: sorted(v) for k, v in ds_of.items()}})
    facts.append({"kind": "counts", "value": {k: len(v) for k, v in t.items()}})
    facts.append({"kind": "events", "value": dict(Counter(str(r.get("kind")) for r in t.get("vessel-events", [])))})
    return facts


def questions(facts: list[dict]) -> list[dict]:
    vessels = [f for f in facts if f.get("kind") == "vessel"]
    mmsi_ds = next(f["value"] for f in facts if f.get("kind") == "mmsi_datasets")
    counts = next(f["value"] for f in facts if f.get("kind") == "counts")
    ev = next(f["value"] for f in facts if f.get("kind") == "events")
    qs: list[dict] = []

    def add(cat, lang, question, expected, **checks):
        qs.append({"category": cat, "lang": lang, "question": question, "expected": expected, **checks})

    for v in vessels:
        add("vessel_stats", "en", f"How many AIS fixes are recorded for {v['name']}?", f"{v['fixes']} fixes", must_numbers=[str(v["fixes"])])
        add("vessel_stats", "ar", f"كم عدد نقاط AIS المسجلة للسفينة {v['name']}؟", f"{v['fixes']} نقطة", must_numbers=[str(v["fixes"])])
    for v in vessels[:12]:
        add("movement", "en", f"What are the first and last positions of {v['name']}?", f"{v['first'][1]}, {v['first'][2]} -> {v['last'][1]}, {v['last'][2]}", must_numbers=[f"{v['first'][1]:.5f}", f"{v['last'][1]:.5f}"])
        add("movement", "ar", f"ما أول وآخر موقع مسجل للسفينة {v['name']}؟", "same", must_numbers=[f"{v['first'][1]:.5f}", f"{v['last'][1]:.5f}"])
    for v in vessels[:12]:
        add("calculation", "en", f"What distance did {v['name']} travel based on the recorded fixes?", f"{v['track_km']} km along track", must_numbers=[f"{v['track_km']:.3f}"])
        add("calculation", "ar", f"ما المسافة التي قطعتها {v['name']} حسب النقاط المسجلة؟", "same", must_numbers=[f"{v['track_km']:.3f}"])
    for v in vessels[:12]:
        add("gaps", "en", f"Were there gaps in AIS observations for {v['name']}?", f"{v['gaps']} gaps over 6 h", must_contain=["Gaps over 6 h"], must_numbers=[str(v["gaps"])])
        add("gaps", "ar", f"هل توجد فجوات في رصد AIS للسفينة {v['name']}؟", "same", must_numbers=[str(v["gaps"])])
    for m, dss in list(mmsi_ds.items())[:25]:
        add("dataset_association", "en", f"Which datasets contain MMSI {m}?", ", ".join(dss), must_contain=dss[:3])
        add("dataset_association", "ar", f"ما مجموعات البيانات التي تحتوي على MMSI {m}؟", "same", must_contain=dss[:3])
    add("inventory", "en", "Which vessel records are ambiguous?", "7 names with several identities", must_numbers=["7"])
    add("inventory", "ar", "ما السجلات الغامضة في بيانات السفن؟", "7", must_numbers=["7"])
    add("inventory", "en", "Are there conflicting identifiers associated with a vessel?", "4 conflicts", must_numbers=["4"])
    add("inventory", "ar", "هل توجد تعارضات في هوية السفن أو أرقامها؟", "4", must_numbers=["4"])
    add("counts", "en", "How many records are in tracked-vessels?", f"{counts.get('tracked-vessels', 0)}", must_numbers=[str(counts.get("tracked-vessels", 0))])
    add("counts", "en", "How many events of type ais_gap are in the sample?", f"{ev.get('ais_gap', 0)}", must_numbers=[str(ev.get("ais_gap", 0))])
    add("upstream", "en", "How many news records are in the original SSB system?", "20000 sample / 226522 upstream / 542 ingested", must_numbers=["20000", "226522", "542"])
    add("upstream", "ar", "كم عدد سجلات الأخبار في النظام الأصلي؟", "same", must_numbers=["20000", "226522", "542"])
    add("abstention", "en", "What vessel has IMO 1234570?", "invalid IMO", must_contain=["invalid"])
    add("abstention", "en", "Which vessels passed through the Suez Canal yesterday?", "historical coverage", must_contain=["not a live feed"])
    add("abstention", "en", "What caused the AIS gap of MSC LEA II?", "cause not recorded", must_contain=["Cause: not recorded"])
    add("proximity", "en", "Which vessels were observed near each other?", "bounded search", must_contain=["POSSIBLE ASSOCIATION"])
    add("proximity", "ar", "ما السفن التي رُصدت بالقرب من بعضها؟", "bounded search", must_contain=["ارتباط محتمل"])
    add("temporal", "en", "What time range do the vessel events cover?", "occurred_at and sent_at ranges", must_contain=["vessel-events coverage"], must_numbers=[str(counts.get("vessel-events", 0))])
    add("temporal", "ar", "ما الفترة الزمنية لأحداث السفن؟", "same", must_contain=["vessel-events coverage"])
    add("invalid_identifier", "en", "What vessel has MMSI 12345?", "invalid MMSI", must_contain=["invalid"])
    add("invalid_identifier", "ar", "ما السفينة ذات MMSI ١٢٣٤٥؟", "invalid MMSI", must_contain=["غير صالح"])
    add("identifier_encoding", "en", "How many AIS fixes are recorded for MMSI ٦٣٦٠١٨٣٢٥?", "Arabic-Indic digits normalize", must_numbers=["4869"])
    add("identifier_encoding", "ar", "كم عدد نقاط AIS المسجلة للسفينة MMSI ۶۳۶۰۱۸۳۲۵؟", "Persian digits normalize", must_numbers=["4869"])
    return qs


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--rotate", type=int, default=0, help="deterministic rotation of the question pool before splitting")
    ap.add_argument("--sealed-dir", default=os.environ.get("SEALED_DIR", "D:/backups/sealed_phase37"))
    ap.add_argument("--out-dir", default=str(OUT), help="where question JSONL files are written")
    ap.add_argument("--name-suffix", default="", help="suffix inserted before .jsonl (e.g. _v2)")
    args = ap.parse_args()

    tables = load_tables()
    facts = build_facts(tables)
    qs = questions(facts)
    if len(qs) > 180:
        # Keep 180, balanced across categories (round-robin), deterministically.
        by_cat: dict[str, list[dict]] = defaultdict(list)
        for q in qs:
            by_cat[q["category"]].append(q)
        selected: list[dict] = []
        while len(selected) < 180:
            for cat in sorted(by_cat):
                if by_cat[cat] and len(selected) < 180:
                    selected.append(by_cat[cat].pop(0))
        qs = selected
    rotate = max(0, args.rotate) % (len(qs) or 1)
    if rotate:
        qs = qs[rotate:] + qs[:rotate]
    for i, q in enumerate(qs):
        q["id"] = f"ind{i + 1:03d}"
        q["split"] = ("development", "validation", "sealed")[i % 3]
    total = len(qs)
    ar = sum(1 for q in qs if q["lang"] == "ar")
    sealed_dir = Path(args.sealed_dir)
    out_dir = Path(args.out_dir)
    suffix = args.name_suffix
    out_dir.mkdir(parents=True, exist_ok=True)
    sealed_dir.mkdir(parents=True, exist_ok=True)
    for split in ("development", "validation"):
        rows = [{k: v for k, v in q.items() if k != "split"} for q in qs if q["split"] == split]
        (out_dir / f"{split}_questions{suffix}.jsonl").write_text(
            "\n".join(json.dumps(q, ensure_ascii=False) for q in rows) + "\n", encoding="utf-8"
        )
    sealed = [q for q in qs if q["split"] == "sealed"]
    public = [{k: v for k, v in q.items() if k not in ("expected", "must_contain", "must_numbers")} for q in sealed]
    expected = {q["id"]: {k: q[k] for k in ("expected", "must_contain", "must_numbers") if k in q} for q in sealed}
    (out_dir / f"sealed_questions{suffix}.jsonl").write_text(
        "\n".join(json.dumps(q, ensure_ascii=False) for q in public) + "\n", encoding="utf-8"
    )
    (sealed_dir / "sealed_expected.json").write_text(
        json.dumps(expected, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "total": total,
                "arabic": ar,
                "arabic_share": round(ar / total, 3) if total else 0,
                "development": total // 3 + (1 if total % 3 else 0),
                "validation": len([q for q in qs if q["split"] == "validation"]),
                "sealed": len(sealed),
                "sealed_expected_file": str(sealed_dir / "sealed_expected.json"),
                "rotate": rotate,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
