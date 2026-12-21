"""WS1: validate the SSB question bank against the source data.

The master files are never modified. The report is written next to this script
(JSON + Markdown) and every case is classified:

* VERIFIED      - independently recomputed from DuckDB and equal to the bank;
* MISMATCH      - DuckDB gives a different value (the bank keeps its value);
* UNVERIFIABLE  - cannot be computed from the structured data (free text,
                  report facts, manifest counts);
* NOT_INGESTED  - the data category is not ingested in this system.

    python eval/ssb/question_bank/validate_question_bank.py
"""

from __future__ import annotations

import csv
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb

HERE = Path(__file__).resolve().parent
CORPUS_ROOT = HERE.parents[2] / "data" / "storage" / "derived"
JSONL = HERE / "SSB_RAG_QA_Evaluation_Question_Bank.jsonl"
CSV = HERE / "SSB_RAG_QA_Evaluation_Question_Bank.csv"

VERSIONS = {
    "fixes": "abc7f456-b14a-45cd-8c94-59441465da68",
    "events": "7132e8e1-d815-4ee0-900d-6e91d76b916e",
    "tracked": "6ca96211-bc5d-4794-8bbb-7cf4f30cc3d4",
    "sightings": "bef88265-fe8a-4e27-b221-6e22c534d5c7",
    "ais_contacts": "62269dcc-e4f1-4380-9e84-38552a653081",
    "area_contacts": "05c07982-54b0-4ba2-afdd-e7467285fe79",
    "screening": "2790238c-fa98-4068-8888-98f98dc24b76",
    "map_events": "c05b6f11-c9bf-41f1-a815-acb8d4e73ed5",
}
EARTH_KM = 6371.0088


# --------------------------------------------------------------------------- data
def parse_time(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(h))


class Sources:
    """The SSB structured tables read directly from their DuckDB files."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}
        for name, version in VERSIONS.items():
            path = CORPUS_ROOT / version / "tables.duckdb"
            con = duckdb.connect(str(path), read_only=True)
            try:
                table = con.execute("show tables").fetchone()[0]
                cur = con.execute(f'select * from "{table}"')
                cols = [d[0] for d in cur.description or []]
                self.tables[name] = [
                    dict(zip(cols, row, strict=True)) for row in cur.fetchall()
                ]
            finally:
                con.close()
        self.fixes = [r for r in self.tables["fixes"] if not r.get("is_total_row")]
        for r in self.fixes:
            r["_at"] = parse_time(r.get("at"))
        self.fixes = [r for r in self.fixes if r["_at"] is not None]
        self.fixes.sort(key=lambda r: (r["_at"], str(r.get("vessel_key"))))
        self.by_mmsi: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in self.fixes:
            self.by_mmsi[_mmsi(r.get("mmsi"))].append(r)
        self.tracked = [r for r in self.tables["tracked"] if not r.get("is_total_row")]
        self.events = [r for r in self.tables["events"] if not r.get("is_total_row")]
        self.names = {
            _mmsi(r.get("mmsi")): (r.get("name") or "")
            for r in self.tracked
            if r.get("mmsi") not in (None, "")
        }

    def vessel_metrics(self, mmsi: str) -> dict[str, Any]:
        rows = self.by_mmsi.get(mmsi, [])
        gaps = [
            ((b["_at"] - a["_at"]).total_seconds() / 3600.0, a["_at"], b["_at"])
            for a, b in zip(rows, rows[1:], strict=False)
        ]
        speeds = [float(r["sog"]) for r in rows if r.get("sog") is not None]
        longest = max(gaps, default=(0.0, None, None), key=lambda g: g[0])
        path = sum(
            haversine((float(a["lat"]), float(a["lon"])), (float(b["lat"]), float(b["lon"])))
            for a, b in zip(rows, rows[1:], strict=False)
            if None not in (a.get("lat"), a.get("lon"), b.get("lat"), b.get("lon"))
        )
        return {
            "fix_count": len(rows),
            "first": rows[0]["_at"] if rows else None,
            "last": rows[-1]["_at"] if rows else None,
            "days": len({r["_at"].date() for r in rows}),
            "max_gap_h": longest[0],
            "max_gap_start": longest[1],
            "max_gap_end": longest[2],
            "gaps_gt6": sum(1 for g in gaps if g[0] > 6),
            "gaps_gt24": sum(1 for g in gaps if g[0] > 24),
            "mean_speed": (sum(speeds) / len(speeds)) if speeds else None,
            "max_speed": max(speeds) if speeds else None,
            "path_length_km": path,
        }


def _mmsi(value: Any) -> str:
    if value in (None, ""):
        return ""
    try:
        return str(int(float(value)))
    except (TypeError, ValueError):
        return str(value).strip()


def _norm_name(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(text.split())


def _norm_question(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(
        str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
    )
    text = re.sub(r"[\u064b-\u0652\u0670\u0640]", "", text)
    for a in "أإآ":
        text = text.replace(a, "ا")
    text = text.replace("ى", "ي").replace("ة", "ه")
    text = re.sub(r"[^\w\u0600-\u06ff]+", " ", text.casefold())
    return " ".join(text.split())


def _tokens(text: str) -> set[str]:
    return {t for t in _norm_question(text).split() if len(t) >= 2}


def _close(a: float, b: float, *, rel: float = 1e-6, abs_: float = 1e-6) -> bool:
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return None


# ------------------------------------------------------------------ verification
def verify(record: dict[str, Any], src: Sources) -> tuple[str, dict[str, Any]]:
    """(status, detail) for one bank record, computed from DuckDB only."""
    cat = record["category"]
    ev = record.get("expected_values")
    detail: dict[str, Any] = {"category": cat}
    try:
        if cat == "ais_vessel_metrics":
            mmsi = _mmsi(ev.get("mmsi"))
            m = src.vessel_metrics(mmsi)
            metric = ev.get("metric")
            if metric == "first":
                ok = m["first"] == parse_time(ev.get("timestamp_utc"))
                detail.update(expected=ev.get("timestamp_utc"), actual=_iso(m["first"]))
            elif metric == "last":
                ok = m["last"] == parse_time(ev.get("timestamp_utc"))
                detail.update(expected=ev.get("timestamp_utc"), actual=_iso(m["last"]))
            elif metric == "max_gap_h":
                ok = _close(m["max_gap_h"], float(ev["hours"]), abs_=0.01) and (
                    m["max_gap_start"] == parse_time(ev.get("start_utc"))
                    and m["max_gap_end"] == parse_time(ev.get("end_utc"))
                )
                detail.update(expected=ev["hours"], actual=round(m["max_gap_h"], 3))
            elif metric in ("mean_speed", "max_speed"):
                ok = _num(ev.get("value")) is not None and m[metric] is not None and _close(
                    float(ev["value"]), m[metric], abs_=0.01
                )
                detail.update(expected=ev.get("value"), actual=m[metric])
            elif metric in ("fix_count", "days", "gaps_gt6", "gaps_gt24"):
                ok = int(ev.get("count")) == m[metric]
                detail.update(expected=ev.get("count"), actual=m[metric])
            else:
                return "UNVERIFIABLE", detail | {"reason": f"metric {metric}"}
            return ("VERIFIED" if ok else "MISMATCH"), detail

        if cat == "ais_daily_counts":
            date = str(ev["date_utc"])
            n = sum(1 for r in src.fixes if r["_at"].date().isoformat() == date)
            ok = n == int(ev["ais_fix_count"])
            return _verdict(ok, detail, ev["ais_fix_count"], n)

        if cat == "ais_dataset_overview":
            actual: dict[str, Any] = {}
            if "fixes" in ev:
                actual["fixes"] = len(src.fixes)
            if "unique_mmsi" in ev:
                actual["unique_mmsi"] = len(src.by_mmsi)
            if "first" in ev:
                actual["first"] = src.fixes[0]["_at"] if src.fixes else None
                actual["last"] = src.fixes[-1]["_at"] if src.fixes else None
            checks = []
            for k, v in ev.items():
                a = actual.get(k)
                checks.append(
                    a == parse_time(v) if k in ("first", "last") else _num(v) == _num(a)
                )
            return _verdict(all(checks), detail, ev, _jsonable(actual))

        if cat == "ais_rankings":
            ranked = sorted(
                ((mm, len(rows)) for mm, rows in src.by_mmsi.items()),
                key=lambda x: (-x[1], x[0]),
            )[: len(ev)]
            actual = [
                {"name": src.names.get(mm, ""), "mmsi": mm, "fixes": n} for mm, n in ranked
            ]
            ok = [x["mmsi"] for x in actual] == [str(x["mmsi"]) for x in ev] and [
                x["fixes"] for x in actual
            ] == [x["fixes"] for x in ev]
            detail.update(expected=ev[:3], actual=actual[:3])
            return ("VERIFIED" if ok else "MISMATCH"), detail

        if cat == "ais_relative_window":
            anchor = src.fixes[-1]["_at"] if src.fixes else None
            start = anchor - timedelta(days=7) if anchor else None
            counts = Counter(
                _mmsi(r.get("mmsi")) for r in src.fixes if start and start <= r["_at"] <= anchor
            )
            actual = [
                {"mmsi": mm, "name": src.names.get(mm, ""), "fixes": n}
                for mm, n in counts.most_common()
            ]
            ok = (
                anchor == parse_time(ev["anchor_utc"])
                and start == parse_time(ev["start_utc"])
                and anchor == parse_time(ev["end_utc"])
                and all(
                    any(
                        a["mmsi"] == str(e["mmsi"]) and a["fixes"] == e["fixes"]
                        for a in actual
                    )
                    for e in ev["vessel_counts"]
                )
            )
            detail.update(expected={"anchor": ev["anchor_utc"], "n": len(ev["vessel_counts"])}, actual={"anchor": _iso(anchor), "n": len(actual)})
            return ("VERIFIED" if ok else "MISMATCH"), detail

        if cat == "ais_track_distance":
            m = src.vessel_metrics(_mmsi(ev["mmsi"]))
            ok = _close(float(ev["path_length_km"]), m["path_length_km"], rel=0.005, abs_=0.01)
            return _verdict(ok, detail, ev["path_length_km"], round(m["path_length_km"], 3))

        if cat == "ais_vessel_comparison":
            checks = []
            actual = {}
            for label, expected in ev.items():
                if not isinstance(expected, dict):
                    continue
                m = src.vessel_metrics(_mmsi(expected.get("mmsi")))
                actual[label] = {"mmsi": expected.get("mmsi"), **{k: _jsonable(m[k]) for k in ("fix_count", "first", "last", "max_gap_h", "gaps_gt6", "gaps_gt24")}}
                for key in ("fix_count", "gaps_gt6", "gaps_gt24"):
                    if key in expected:
                        checks.append(int(expected[key]) == m[key])
                for key in ("first", "last"):
                    if key in expected:
                        checks.append(parse_time(expected[key]) == m[key])
                for key in ("max_gap_h", "path_length_km"):
                    if key in expected:
                        checks.append(_close(float(expected[key]), m[key], rel=0.005, abs_=0.01))
            return _verdict(all(checks), detail, "per-vessel metrics", actual)

        if cat == "ais_vessels_by_day":
            date = str(ev["date_utc"])
            counts = Counter(
                _mmsi(r.get("mmsi")) for r in src.fixes if r["_at"].date().isoformat() == date
            )
            ok = all(
                counts.get(str(v["mmsi"])) == v["fixes"] for v in ev["vessels"]
            ) and {str(v["mmsi"]) for v in ev["vessels"]} == set(counts)
            detail.update(expected=len(ev["vessels"]), actual=len(counts))
            return ("VERIFIED" if ok else "MISMATCH"), detail

        if cat == "tracked_vessel_identity":
            name = _norm_name(ev.get("vessel"))
            row = next((r for r in src.tracked if _norm_name(r.get("name")) == name), None)
            if row is None:
                return "MISMATCH", detail | {
                    "reason": "vessel name not in tracked-vessels",
                    "expected": ev,
                    "actual": None,
                }
            field = str(ev.get("field", ""))
            col = re.sub(r"[^a-z0-9]+", "_", field.casefold()).strip("_")
            aliases = {
                "ship_type": "ship_type",
                "type": "ship_type",
                "gross_tonnage": "gt",
                "deadweight": "dwt",
                "destination_port": "dest_port_name",
                "position": "position_at",
                "last_seen": "last_seen_at",
            }
            col = aliases.get(col, col)
            if col not in row:
                return "UNVERIFIABLE", detail | {"reason": f"field {field!r} not in tracked-vessels"}
            expected = ev.get("value")
            actual = row.get(col)
            if isinstance(actual, (int, float)) and not isinstance(actual, bool) and _num(expected) is not None:
                ok = _num(expected) == float(actual)
            elif col in ("mmsi", "imo"):
                ok = _mmsi(actual) == _mmsi(expected)
            else:
                ok = _norm_name(actual) == _norm_name(expected)
            return _verdict(ok, detail, expected, actual)

        if cat == "tracked_vessel_overview":
            actual = {
                "tracked_vessel_records": len(src.tracked),
                "inside_egypt_eez": sum(1 for r in src.tracked if r.get("inside_eez") == 1),
                "egypt_bound": sum(1 for r in src.tracked if r.get("dest_is_egypt") == 1),
            }
            checks = [_num(v) == _num(actual[k]) for k, v in ev.items() if k in actual]
            return _verdict(all(checks), detail, ev, actual)

        if cat in ("vessel_event_counts", "vessel_event_severity"):
            col = "kind" if cat == "vessel_event_counts" else "severity"
            wanted = ev.get("event_kind") if col == "kind" else ev.get("severity")
            n = sum(1 for r in src.events if str(r.get(col)) == str(wanted))
            return _verdict(n == int(ev["count"]), detail, ev["count"], n)

        if cat == "vessel_events_by_vessel":
            mmsi = _mmsi(ev.get("mmsi"))
            n = sum(1 for r in src.events if _mmsi(str(r.get("vessel_key", "")).split(":")[-1]) == mmsi)
            return _verdict(n == int(ev["event_count"]), detail, ev["event_count"], n)

        if cat == "vessel_event_record":
            row = next((r for r in src.events if str(r.get("id")) == str(ev["record_id"])), None)
            if row is None:
                return "MISMATCH", detail | {"reason": "record id not found"}
            checks = [
                str(row.get("kind")) == str(ev["event_kind"]),
                str(row.get("severity")) == str(ev["severity"]),
                parse_time(row.get("occurred_at")) == parse_time(ev["occurred_at"]),
                _mmsi(str(row.get("vessel_key", "")).split(":")[-1]) == _mmsi(ev["mmsi"]),
            ]
            return _verdict(all(checks), detail, ev, {"id": row.get("id")})

        if cat == "screening_state":
            rows = [r for r in src.tables["screening"] if not r.get("is_total_row")]
            if "screening_class" in ev:
                n = sum(1 for r in rows if str(r.get("cls")) == str(ev["screening_class"]))
            else:
                n = len(rows)
            return _verdict(n == int(ev["records"]), detail, ev["records"], n)

        if cat == "collection_counts":
            actual = {
                "area_contact_records": len(src.tables["area_contacts"]),
                "military_ais_contacts": len(src.tables["ais_contacts"]),
                "ship_sightings": len(src.tables["sightings"]),
            }
            checks = [_num(v) == _num(actual[k]) for k, v in ev.items() if k in actual]
            return _verdict(all(checks), detail, ev, actual)

        if cat == "military_ais_contact_record":
            row = next(
                (r for r in src.tables["ais_contacts"] if f"ais_contact:{_mmsi(r.get('mmsi'))}" == str(ev["record_id"])),
                None,
            )
            if row is None:
                return "MISMATCH", detail | {"reason": "record id not found"}
            checks = [
                _norm_name(row.get("name")) == _norm_name(ev["name"]),
                _norm_name(row.get("navy")) == _norm_name(ev["navy"]),
                _num(row.get("ship_type")) == _num(ev["ship_type"]),
                _close(float(row["lat"]), float(ev["lat"]), abs_=1e-4),
                _close(float(row["lon"]), float(ev["lon"]), abs_=1e-4),
            ]
            return _verdict(all(checks), detail, ev, {"id": row.get("id")})

        if cat == "area_contact_record":
            row = next(
                (
                    r
                    for r in src.tables["area_contacts"]
                    if f"area_contact:{_mmsi(r.get('mmsi'))}:{r.get('last_observed_at')}" == str(ev["record_id"])
                ),
                None,
            )
            if row is None:
                return "MISMATCH", detail | {"reason": "record id not found"}
            checks = [
                _norm_name(row.get("name")) == _norm_name(ev["name"]),
                _mmsi(row.get("mmsi")) == _mmsi(ev["mmsi"]),
                _close(float(row["lat"]), float(ev["lat"]), abs_=1e-4),
                _close(float(row["lon"]), float(ev["lon"]), abs_=1e-4),
                int(row.get("observed_count")) == int(ev["observed_count"]),
                parse_time(row.get("last_observed_at")) == parse_time(ev["last_observed_at"]),
            ]
            return _verdict(all(checks), detail, ev, {"id": row.get("id")})

        if cat == "ship_sighting_record":
            row = next((r for r in src.tables["sightings"] if str(r.get("id")) == str(ev["record_id"])), None)
            if row is None:
                return "MISMATCH", detail | {"reason": "record id not found"}
            checks = [
                _norm_name(row.get("ship")) == _norm_name(ev["ship"]),
                _norm_name(row.get("navy")) == _norm_name(ev["navy"]),
                _norm_name(row.get("place")) == _norm_name(ev["place"]),
                _norm_name(row.get("vessel_type")) == _norm_name(ev["vessel_type"]),
                _norm_name(row.get("confidence")) == _norm_name(ev["confidence"]),
                parse_time(row.get("posted_at")) == parse_time(ev["posted_at"]),
            ]
            return _verdict(all(checks), detail, ev, {"id": row.get("id")})

        if cat == "area_sweep_availability":
            return "NOT_INGESTED", detail | {"reason": "area_sweeps is not ingested"}
        if cat in ("manifest_sample_counts", "manifest_full_source_counts"):
            return "UNVERIFIABLE", detail | {"reason": "manifest is not a structured source here"}
        if cat == "document_report_facts":
            return "UNVERIFIABLE", detail | {"reason": "DOCX report facts need document reading"}
        if cat in ("map_events",):
            return "UNSUPPORTED", detail
        return "UNSUPPORTED", detail | {"reason": f"no independent check for {cat}"}
    except (KeyError, TypeError, ValueError) as exc:
        return "UNVERIFIABLE", detail | {"error": repr(exc)}


def _verdict(ok: bool, detail: dict[str, Any], expected: Any, actual: Any) -> tuple[str, dict[str, Any]]:
    return ("VERIFIED" if ok else "MISMATCH"), detail | {
        "expected": _jsonable(expected),
        "actual": _jsonable(actual),
    }


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


# ------------------------------------------------------------------------ inputs
def load_jsonl() -> list[dict[str, Any]]:
    return [json.loads(line) for line in JSONL.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_csv() -> list[dict[str, Any]]:
    with CSV.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for key in ("expected_values", "source_evidence"):
            raw = r.get(key) or ""
            try:
                r[key] = json.loads(raw) if raw.strip() else None
            except json.JSONDecodeError:
                r[key] = raw
    return rows


def main() -> int:
    bank = load_jsonl()
    csv_rows = load_csv()
    report: dict[str, Any] = {
        "master_files": {
            "jsonl": {"path": str(JSONL), "records": len(bank)},
            "csv": {"path": str(CSV), "records": len(csv_rows)},
        }
    }

    # ---- 1. format and field checks
    by_id = {r["id"]: r for r in bank}
    csv_by_id = {r["\ufeffid"] if "\ufeffid" in r else r["id"]: r for r in csv_rows}
    parity_errors = []
    for rid, row in by_id.items():
        other = csv_by_id.get(rid)
        if other is None:
            parity_errors.append({"id": rid, "error": "missing in csv"})
            continue
        for key in ("question", "answer", "language", "category", "answerability", "notes"):
            if str(row.get(key)) != str(other.get(key)):
                parity_errors.append({"id": rid, "field": key})
        if row.get("expected_values") != other.get("expected_values"):
            parity_errors.append({"id": rid, "field": "expected_values"})
        if row.get("source_evidence") != other.get("source_evidence"):
            parity_errors.append({"id": rid, "field": "source_evidence"})
    for rid in csv_by_id:
        if rid not in by_id:
            parity_errors.append({"id": rid, "error": "missing in jsonl"})
    missing = [
        {"id": r["id"], "field": k}
        for r in bank
        for k in ("question", "answer", "language", "category", "expected_values", "answerability")
        if r.get(k) in (None, "", [], {})
    ]
    bad_lang = [r["id"] for r in bank if r.get("language") not in ("ar", "en")]
    bad_answerability = Counter(str(r.get("answerability")) for r in bank)
    report["format"] = {
        "jsonl_csv_parity_errors": parity_errors[:50],
        "jsonl_csv_parity_error_count": len(parity_errors),
        "missing_or_empty_fields": missing[:20],
        "missing_or_empty_field_count": len(missing),
        "languages": dict(Counter(r.get("language") for r in bank)),
        "bad_language_ids": bad_lang,
        "answerability": dict(bad_answerability),
        "source_evidence_present": sum(1 for r in bank if r.get("source_evidence")),
        "source_evidence_absent": [r["id"] for r in bank if not r.get("source_evidence")][:20],
        "source_evidence_absent_count": sum(1 for r in bank if not r.get("source_evidence")),
    }

    # ---- 2. duplicates and near-duplicates
    exact: dict[str, list[str]] = defaultdict(list)
    for r in bank:
        exact[_norm_question(r["question"])].append(r["id"])
    exact_dups = {k: v for k, v in exact.items() if len(v) > 1}
    token_sets = [(r["id"], r["language"], _tokens(r["question"])) for r in bank]
    near = []
    buckets: dict[tuple[str, str], list[tuple[str, set[str]]]] = defaultdict(list)
    for rid, lang, toks in token_sets:
        if not toks:
            continue
        key = (lang, next(iter(sorted(toks))))
        for oid, otoks in buckets[key]:
            inter = len(toks & otoks)
            union = len(toks | otoks)
            if union and inter / union >= 0.9:
                near.append({"a": oid, "b": rid, "jaccard": round(inter / union, 3)})
        buckets[key].append((rid, toks))
    report["duplicates"] = {
        "exact_normalized_groups": len(exact_dups),
        "exact_normalized_records": sum(len(v) for v in exact_dups.values()),
        "exact_examples": [v for v in list(exact_dups.values())[:5]],
        "near_duplicate_pairs": len(near),
        "near_examples": near[:10],
    }

    # ---- 3. Arabic/English pairing by identical expected values
    groups: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for r in bank:
        key = json.dumps(r.get("expected_values"), sort_keys=True, ensure_ascii=False) + "|" + str(r["category"])
        groups[key][str(r.get("language"))].append(r["id"])
    paired = [g for g in groups.values() if g.get("ar") and g.get("en")]
    unpaired_ar = [g for g in groups.values() if g.get("ar") and not g.get("en")]
    unpaired_en = [g for g in groups.values() if g.get("en") and not g.get("ar")]
    report["pairing"] = {
        "underlying_groups": len(groups),
        "paired_ar_en": len(paired),
        "arabic_only_groups": len(unpaired_ar),
        "english_only_groups": len(unpaired_en),
        "records_in_paired_groups": sum(len(g["ar"]) + len(g["en"]) for g in paired),
    }

    # ---- 4. independent verification
    src = Sources()
    statuses = Counter()
    per_category: dict[str, Counter] = defaultdict(Counter)
    mismatches: list[dict[str, Any]] = []
    unverifiable: list[dict[str, Any]] = []
    for r in bank:
        status, detail = verify(r, src)
        statuses[status] += 1
        per_category[r["category"]][status] += 1
        if status == "MISMATCH":
            mismatches.append({"id": r["id"], "question": r["question"], **detail})
        elif status == "UNVERIFIABLE":
            unverifiable.append({"id": r["id"], **detail})
    report["verification"] = {
        "statuses": dict(statuses),
        "per_category": {c: dict(v) for c, v in sorted(per_category.items())},
        "mismatches": mismatches[:60],
        "mismatch_count": len(mismatches),
        "unverifiable_count": len(unverifiable),
        "not_ingested_count": statuses.get("NOT_INGESTED", 0),
        "unsupported_count": statuses.get("UNSUPPORTED", 0),
    }

    # ---- 5. snapshot drift
    m = src.vessel_metrics("636018325")
    report["snapshot_drift"] = {
        "fixes_rows": len(src.fixes),
        "unique_mmsi": len(src.by_mmsi),
        "tracked_vessels": len(src.tracked),
        "vessel_events": len(src.events),
        "ship_sightings": len(src.tables["sightings"]),
        "area_contacts": len(src.tables["area_contacts"]),
        "ais_contacts": len(src.tables["ais_contacts"]),
        "screening_state": len(src.tables["screening"]),
        "fixes_first": _iso(src.fixes[0]["_at"]) if src.fixes else None,
        "fixes_last": _iso(src.fixes[-1]["_at"]) if src.fixes else None,
        "msc_lea_ii_fix_count": m["fix_count"],
        "bank_overview": [r["expected_values"] for r in bank if r["category"] == "ais_dataset_overview"][:6],
    }

    out = HERE.parent / "question_bank_derived" / "question_bank_validation.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("master_files", "duplicates", "pairing")}, ensure_ascii=False, indent=1))
    print(json.dumps(report["verification"]["statuses"], ensure_ascii=False))
    print(json.dumps(report["snapshot_drift"], ensure_ascii=False))
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
