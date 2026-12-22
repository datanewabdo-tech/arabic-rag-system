"""Deterministic SSB structured questions: vessel/AIS/geo computations over stored tables.

The LLM never computes a number here. This module:
1. loads the SSB structured tables the user may read (existing DuckDB files),
2. resolves the vessel by MMSI/IMO/vessel_key, then unique name (ambiguous -> ask),
3. parses the requested period from the question (never inventing a year),
4. runs the pure functions of :mod:`app.ssb.structured`,
5. formats a bilingual answer with coverage and a citation to the underlying table.

It returns ``None`` when the question is not an SSB structured question, so the
caller keeps the existing ``table_calc`` / ``fact`` behaviour.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentRole, DocumentVersion, TableRecord
from app.ingestion.stages.tables import duckdb_key
from app.services.storage import LocalStorage
from app.ssb import structured as S

MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
MONTHS_AR = {
    "┘è┘å╪º┘è╪▒": 1,
    "┘ü╪¿╪▒╪º┘è╪▒": 2,
    "┘à╪º╪▒╪│": 3,
    "╪ú╪¿╪▒┘è┘ä": 4,
    "╪º╪¿╪▒┘è┘ä": 4,
    "┘à╪º┘è┘ê": 5,
    "┘è┘ê┘å┘è┘ê": 6,
    "┘è┘ê┘ä┘è┘ê": 7,
    "╪ú╪║╪│╪╖╪│": 8,
    "╪º╪║╪│╪╖╪│": 8,
    "╪│╪¿╪¬┘à╪¿╪▒": 9,
    "╪ú┘â╪¬┘ê╪¿╪▒": 10,
    "╪º┘â╪¬┘ê╪¿╪▒": 10,
    "┘å┘ê┘ü┘à╪¿╪▒": 11,
    "╪»┘è╪│┘à╪¿╪▒": 12,
}

_INTENTS = (
    (
        "movement",
        r"movement|history|track|route|trajectory|positions?|where was|where is|"
        r"╪¡╪▒┘â╪⌐|╪¬╪¡╪▒┘â|╪│╪¼┘ä|╪¬╪¬╪¿╪╣|┘à╪│╪º╪▒|╪ú┘è┘å|╪º┘è┘å|┘à┘ê╪º┘é╪╣|╪º┘ä┘à┘ê╪º┘é╪╣",
    ),
    ("first_last", r"\bfirst\b|\blast\b|╪ú┘ê┘ä|╪ó╪«╪▒|╪º┘ê┘ä|╪º╪«╪▒"),
    (
        "count",
        r"how many.{0,25}(fix|position)|number of (fix|position)|fix(es)? count|"
        r"┘â┘à ╪╣╪»╪»|╪╣╪»╪» ╪º┘ä┘å┘é╪º╪╖",
    ),
    ("distance", r"distance|┘à╪│╪º┘ü╪⌐"),
    ("speed", r"\bspeed\b|\bsog\b|╪º┘ä╪│╪▒╪╣╪⌐"),
    ("gaps", r"\bgap|gaps|╪º┘å┘é╪╖╪º╪╣|┘ü╪¼┘ê╪⌐|┘ü╪¼┘ê╪º╪¬"),
    ("visited", r"visit|revisit|return|previously|╪▓╪º╪▒|╪│╪¿┘é|╪╣╪º╪»╪¬|╪╣╪º╪»"),
    ("nearby", r"nearby|proximity|close to|┘é╪▒┘è╪¿|╪¿╪º┘ä┘é╪▒╪¿"),
    ("activity", r"activity|per day|by day|daily|╪º┘ä┘å╪┤╪º╪╖|┘è┘ê┘à┘è|╪º┘ä┘è┘ê┘à┘è╪⌐"),
    # these pass the intent gate; the geo/proximity/cross branches decide the answer
    (
        "geo",
        r"bounding box|\bbbox\b|\bwithin\s+\d|radius|\d+\s*km\b|red sea|gulf of suez|"
        r"suez canal|bab[ -]el|mediterranean|┘å╪╡┘ü ┘é╪╖╪▒|╪»╪º╪ª╪▒╪⌐|╪º┘ä╪¿╪¡╪▒ ╪º┘ä╪ú╪¡┘à╪▒|╪«┘ä┘è╪¼|┘é┘å╪º╪⌐ ╪º┘ä╪│┘ê┘è╪│|╪¿╪º╪¿ ╪º┘ä┘à┘å╪»╪¿",
    ),
    ("proximity", r"near each other|close to each other|╪¿╪º┘ä┘é╪▒╪¿ ┘à┘å ╪¿╪╣╪╢|┘é╪▒╪¿ ╪¿╪╣╪╢┘ç╪º"),
    ("cross", r"associated with|linked to|related to|┘à╪▒╪¬╪¿╪╖|┘à╪¬╪╡┘ä╪⌐"),
)


@dataclass
class SsbResult:
    """A deterministic SSB answer, ready to become a pipeline ``Answer``."""

    text: str
    sql: str
    source_file: str
    source_version: str
    source_document: str
    source_sheet: str


def _intent(question: str) -> str | None:
    low = question.lower()
    found = [name for name, pat in _INTENTS if re.search(pat, low)]
    if not found:
        return None
    return "movement" if "movement" in found else found[0]


_SSB_TABLE_KEYS = {
    "ssb:table:fixes": "fixes",
    "ssb:table:tracked-vessels": "vessels",
    "ssb:table:vessel-events": "events",
    "ssb:table:ship-sightings": "sightings",
}
#: Questions about which datasets the SSB knowledge base contains.
_DATASET_QUESTION = re.compile(
    r"\b(datasets?|data sets?|inventory|derived|duplicates?|operational metadata|"
    r"which data|what data)\b|"
    r"(┘à╪¼┘à┘ê╪╣╪º╪¬ ╪º┘ä╪¿┘è╪º┘å╪º╪¬|╪º┘ä╪¿┘è╪º┘å╪º╪¬ ╪º┘ä┘à╪¬╪º╪¡╪⌐|┘à╪º ┘ç┘è ╪º┘ä╪¿┘è╪º┘å╪º╪¬|╪ú┘è ╪º┘ä╪¿┘è╪º┘å╪º╪¬|╪º┘ä┘à╪«╪▓┘ê┘å|╪º┘ä╪¬╪╡╪»┘è╪▒ ╪º┘ä┘à╪┤╪¬┘é)",
    re.IGNORECASE,
)
_VESSEL_TOPIC = re.compile(
    r"\bvessel|\bship|\bais\b|\bmmsi\b|\bimo\b|╪│┘ü┘è┘å|╪º┘ä╪│┘ü┘å|╪º┘ä┘à╪▒╪º┘â╪¿", re.IGNORECASE
)


#: Which structured table document supplies which catalogue dataset.
_TABLE_DATASET = {
    "ssb:table:fixes": "ais_fixes",
    "ssb:table:tracked-vessels": "vessels/",
    "ssb:table:vessel-events": "vessel_events/",
    "ssb:table:screening-state": "screening_alert_state/",
    "ssb:table:ais-contacts": "ais_contacts/",
    "ssb:table:area-contacts": "area_contacts/",
    "ssb:table:map-events": "map_events/",
    "ssb:table:ship-sightings": "ship_sightings/",
}
_CATALOG: dict[str, Any] | None = None


def dataset_catalog() -> dict[str, Any]:
    """The checked-in catalogue generated from the sample manifest."""
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = json.loads(
            (Path(__file__).with_name("dataset_catalog.json")).read_text(encoding="utf-8")
        )
    return _CATALOG


def dataset_inventory(session: Session, roles: list[int]) -> list[dict[str, Any]]:
    """Every known SSB dataset with its ingestion status and provenance.

    Availability comes from ``dataset_catalog.json`` (generated from the sample
    manifest, never from a vector search); ingested counts come from the document
    registry filtered by the user's roles. Nothing here is hard-coded.
    """
    rows = session.execute(
        select(Document.document_key, DocumentVersion.file_metadata, DocumentVersion.languages)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .join(DocumentRole, DocumentRole.document_id == Document.id)
        .where(
            Document.document_key.like("ssb:%"),
            DocumentVersion.is_latest.is_(True),
            DocumentRole.role_id.in_(roles),
            Document.deleted_at.is_(None),
        )
    ).all()
    registry: dict[str, dict[str, Any]] = {}
    for key, meta, languages in rows:
        ssb = (meta or {}).get("ssb") or {}
        if key.startswith("ssb:report:"):
            name = "reports"
        elif key.startswith("ssb:doc:"):
            name = "documentation"
        elif key.startswith("ssb:table:"):
            name = _TABLE_DATASET.get(key, "structured tables")
        else:
            coll = ssb.get("collection") or "?"
            kind = ssb.get("kind") or ""
            name = f"{coll}/{kind}" if kind else f"{coll}/"
        g = registry.setdefault(
            name, {"ingested": 0, "languages": set(), "first": None, "last": None}
        )
        g["ingested"] += 1
        g["languages"].update(languages or [])
        when = ssb.get("occurred_at") or ssb.get("recorded_at")
        if when:
            g["first"] = min(g["first"] or when, when)
            g["last"] = max(g["last"] or when, when)
    cat = dataset_catalog()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for e in cat.get("datasets") or []:
        did = str(e["dataset_id"])
        seen.add(did)
        reg = registry.get(did, {})
        ingested = int(reg.get("ingested", 0))
        available = e.get("available_count")
        if e.get("canonical_or_derived") == "derived":
            status = "derived"
        elif e.get("source_type") == "operational" or did.startswith("source_runs"):
            status = "operational"
        elif ingested:
            status = "ingested"
        else:
            status = "not_ingested"
        out.append(
            {
                **e,
                "ingested_count": ingested,
                "ingestion_status": status,
                "language_ingested": sorted(reg.get("languages") or []),
                "first_ingested": reg.get("first"),
                "last_ingested": reg.get("last"),
            }
        )
    for name, reg in sorted(registry.items()):
        if name in seen:
            continue
        out.append(
            {
                "dataset_id": name,
                "dataset_name_en": name,
                "dataset_name_ar": name,
                "source_file": "documents.jsonl",
                "source_type": "record_collection",
                "source_format": "jsonl",
                "available_count": None,
                "source_total": None,
                "sample_cap": None,
                "language": {},
                "timestamp_fields": ["occurred_at", "recorded_at"],
                "coordinate_fields": [],
                "identifier_fields": ["id"],
                "canonical_or_derived": "canonical",
                "duplicate_of": None,
                "ingested_count": int(reg["ingested"]),
                "ingestion_status": "ingested",
                "language_ingested": sorted(reg.get("languages") or []),
                "first_ingested": reg.get("first"),
                "last_ingested": reg.get("last"),
                "provenance": "documents registry",
            }
        )
    return out


_EVENT_COUNT = re.compile(r"(vessel\s+events?|\bevents?\b|╪ú╪¡╪»╪º╪½|╪¡╪»╪½)", re.IGNORECASE)
_COUNT = re.compile(r"how many|count|number of|┘â┘à ╪╣╪»╪»|╪╣╪»╪»", re.IGNORECASE)


def name_associations(
    vessel: S.Vessel,
    sightings: list[dict[str, Any]],
    fixes: list[S.Fix],
    *,
    window_hours: float = 6,
) -> list[dict[str, Any]]:
    """Possible name-based associations between a vessel and ship sightings.

    A name is a **lead, never identity**: each result records the sighting's own
    id/place/time, the method, the classification ``possible`` and how many AIS
    fixes fall in a time window around it (a time association, not a link).
    """
    name = (vessel.name or "").strip().lower()
    if not name:
        return []
    out: list[dict[str, Any]] = []
    for r in sightings:
        ship = str(r.get("ship") or "")
        if name not in ship.lower():
            continue
        at = S.parse_time(r.get("posted_at") or r.get("collected_at"))
        near = (
            len(
                [
                    f
                    for f in fixes
                    if at is not None and abs((f.at - at).total_seconds()) <= window_hours * 3600
                ]
            )
            if at is not None
            else 0
        )
        out.append(
            {
                "id": r.get("id"),
                "ship": ship,
                "place": r.get("place"),
                "at": at,
                "method": "name substring",
                "confidence": "possible",
                "fixes_within_window": near,
            }
        )
    return out


def _match_event_kind(question: str, rows: list[dict[str, Any]]) -> str | None:
    """The stored event kind the question names ("AIS gap" -> ais_gap), if one."""
    norm = re.sub(r"[_\-]+", " ", question.lower())
    kinds = {str(r.get("kind") or "") for r in rows if r.get("kind")}
    for kind in sorted(kinds, key=len, reverse=True):
        if re.sub(r"[_\-]+", " ", kind.lower()) in norm:
            return kind
    return None


def load_ssb_tables(
    session: Session, roles: list[int], storage: LocalStorage
) -> dict[str, dict[str, Any]]:
    """Readable SSB structured tables: name -> {rows, columns, provenance}."""
    rows = session.execute(
        select(TableRecord, DocumentVersion, Document)
        .join(DocumentVersion, DocumentVersion.id == TableRecord.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(DocumentRole, DocumentRole.document_id == Document.id)
        .where(
            Document.document_key.like("ssb:%"),
            DocumentVersion.is_latest.is_(True),
            DocumentRole.role_id.in_(roles),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.document_key, TableRecord.duckdb_table)
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for record, version, document in rows:
        role = _SSB_TABLE_KEYS.get(document.document_key)
        if role is None or role in out:
            continue
        path = storage.local_path(duckdb_key(version.id))
        if not path.exists():
            continue
        import duckdb

        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{path.as_posix()}' AS v (READ_ONLY)")
            # the DuckDB file holds the local name (u1_t1); the registry prefixes the version
            local = record.duckdb_table.split("_", 1)[1]
            cur = con.execute(f'SELECT * FROM v."{local.replace(chr(34), chr(34) * 2)}"')
            columns = [d[0] for d in cur.description or []]
            data = [dict(zip(columns, r, strict=True)) for r in cur.fetchall()]
        finally:
            con.close()
        out[role] = {
            "rows": data,
            "columns": columns,
            "file_name": version.file_name,
            "version_id": str(version.id),
            "document_id": str(document.id),
            "duckdb_table": record.duckdb_table,
            "sheet": record.sheet,
        }
    return out


def _vessels(tables: dict[str, dict[str, Any]]) -> list[S.Vessel]:
    out = []
    for r in (tables.get("vessels") or {}).get("rows", []):
        out.append(
            S.Vessel(
                key=str(r.get("key") or r.get("vessel_key") or ""),
                mmsi=str(r["mmsi"]) if r.get("mmsi") else None,
                imo=str(r["imo"]) if r.get("imo") else None,
                name=str(r["name"]) if r.get("name") else None,
                flag=str(r["flag"]) if r.get("flag") else None,
                ship_type=str(r["ship_type"]) if r.get("ship_type") else None,
            )
        )
    return out


def _find_vessel(question: str, vessels: list[S.Vessel]) -> tuple[S.Vessel | None, list[S.Vessel]]:
    m = re.search(r"\b\d{9}\b", question)
    if m:
        return S.resolve_vessel(vessels, m.group(0))
    m = re.search(r"\b\d{7}\b", question)
    if m:
        return S.resolve_vessel(vessels, m.group(0))
    low = question.lower()
    named = [v for v in vessels if v.name and v.name.lower() in low]
    if len(named) == 1:
        return named[0], named
    if len(named) > 1:
        return None, named
    # No full name: a distinctive name word may still identify one vessel - or
    # several, and then the answer is a clarification question, never a guess.
    partial = [
        v
        for v in vessels
        if v.name and any(w.lower() in low for w in v.name.split() if len(w) >= 4)
    ]
    if len(partial) == 1:
        return partial[0], partial
    return None, partial


def _period(
    question: str, fixes: list[S.Fix]
) -> tuple[datetime | None, datetime | None, str, str | None]:
    """(start, end, label, clarification) from the question, never inventing a year."""
    low = question.lower()
    iso = re.findall(r"\b(20\d{2})-(\d{2})-(\d{2})\b", question)
    if len(iso) >= 2:
        start = datetime(int(iso[0][0]), int(iso[0][1]), int(iso[0][2]), tzinfo=UTC)
        end = datetime(int(iso[1][0]), int(iso[1][1]), int(iso[1][2]), tzinfo=UTC) + timedelta(
            days=1
        )
        return (
            start,
            end,
            f"{iso[0][0]}-{iso[0][1]}-{iso[0][2]} to {iso[1][0]}-{iso[1][1]}-{iso[1][2]}",
            None,
        )
    rel = re.search(
        r"last\s+(\d{1,3})\s+days?|╪ó╪«╪▒\s+(\d{1,3})\s+┘è┘ê┘à|╪«┘ä╪º┘ä\s+(\d{1,3})\s+┘è┘ê┘à",
        question,
        re.IGNORECASE,
    )
    if rel and fixes:
        days = int(next(g for g in rel.groups() if g))
        end = max(f.at for f in fixes) + timedelta(seconds=1)
        return end - timedelta(days=days), end, f"last {days} days", None
    month = None
    for name, num in {**MONTHS, **MONTHS_AR}.items():
        if re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", low):
            month = num
            break
    if month is None:
        return None, None, "all available fixes", None
    year_m = re.search(r"\b(20\d{2})\b", question)
    years = sorted({f.at.year for f in fixes if f.at.month == month})
    if year_m:
        year = int(year_m.group(1))
    elif len(years) == 1:
        year = years[0]
    elif not years and len({f.at.year for f in fixes}) == 1:
        # The month has no fixes at all: use the only year in the data so the
        # answer can say "no fixes in that month" instead of asking needlessly.
        year = fixes[0].at.year
    elif not years:
        return None, None, f"month {month}", "no fixes in that month; say which year"
    else:
        return (
            None,
            None,
            f"month {month}",
            f"the sample has that month in several years ({years}); say which year",
        )
    start = datetime(year, month, 1, tzinfo=UTC)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=UTC)
    return start, end, f"{year}-{month:02d}", None


def _fmt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M UTC") if dt else "-"


def _history_answer(
    vessel: S.Vessel,
    fixes: list[S.Fix],
    start: datetime | None,
    end: datetime | None,
    label: str,
    lang: str,
) -> str:
    span = S.time_span(fixes)
    dist = S.distance_summary(fixes)
    speed = S.speed_summary(fixes)
    gaps = S.detect_gaps(fixes, threshold_minutes=360)
    visits = S.visited_locations(fixes, radius_km=1.0)
    lines: list[str] = []
    if not fixes:
        lines.append(
            "No AIS fixes are available for this vessel in the requested period."
            if lang == "en"
            else "┘ä╪º ╪¬┘ê╪¼╪» ┘å┘é╪º╪╖ AIS ┘à╪¬╪º╪¡╪⌐ ┘ä┘ç╪░┘ç ╪º┘ä╪│┘ü┘è┘å╪⌐ ┘ü┘è ╪º┘ä┘ü╪¬╪▒╪⌐ ╪º┘ä┘à╪╖┘ä┘ê╪¿╪⌐."
        )
        return "\n".join(lines)
    if lang == "en":
        lines.append(
            f"Vessel: {vessel.name or vessel.key} (vessel key {vessel.key}, MMSI {vessel.mmsi or '-'}, IMO {vessel.imo or '-'})"
        )
        lines.append(f"Period: {label}; AIS fixes: {len(fixes)}")
        lines.append(
            f"First observed: {_fmt(span['first'])} at {fixes[0].lat:.5f}, {fixes[0].lon:.5f}"
        )
        lines.append(
            f"Last observed: {_fmt(span['last'])} at {fixes[-1].lat:.5f}, {fixes[-1].lon:.5f}"
        )
        lines.append(
            f"Distance along the observed track: {dist['track_km']} km over {dist['fixes_used']} fixes "
            f"(haversine; straight line between endpoints {dist['straight_km']} km)"
        )
        if dist["sparse"]:
            lines.append(
                "The track is sparse (few fixes or long gaps): this is not a complete route."
            )
        if speed["observations"]:
            lines.append(
                f"Recorded SOG: min {speed['min_kn']} kn, max {speed['max_kn']} kn, mean {speed['mean_kn']} kn "
                f"({speed['observations']} observations; no speed is derived from positions)"
            )
        else:
            lines.append("No recorded SOG values: no speed is derived from the track.")
        if gaps:
            lines.append(f"Gaps over 6 h between fixes: {len(gaps)}")
            for g in gaps[:5]:
                lines.append(
                    f"  - from {_fmt(g['before'].at)} to {_fmt(g['after'].at)}: {g['minutes'] / 60:.1f} h "
                    "(missing AIS data, not evidence of intent)"
                )
        if visits:
            revisited = S.revisited_locations(fixes, radius_km=1.0)
            lines.append(
                f"Distinct stay areas (1 km): {len(visits)}; returned to: {len(revisited)}"
            )
            for v in visits[:8]:
                lines.append(
                    f"  - {v['lat']:.5f}, {v['lon']:.5f} from {_fmt(v['first_at'])} to {_fmt(v['last_at'])}"
                )
        lines.append(
            "Coverage note: this is a capped SSB sample and AIS coverage is uneven; "
            "no position was interpolated and no cause is attributed to a gap."
        )
    else:
        lines.append(
            f"╪º┘ä╪│┘ü┘è┘å╪⌐: {vessel.name or vessel.key} (┘à┘ü╪¬╪º╪¡ {vessel.key}╪î MMSI {vessel.mmsi or '-'}╪î IMO {vessel.imo or '-'})"
        )
        lines.append(f"╪º┘ä┘ü╪¬╪▒╪⌐: {label}╪¢ ╪╣╪»╪» ┘å┘é╪º╪╖ AIS: {len(fixes)}")
        lines.append(f"╪ú┘ê┘ä ╪▒╪╡╪»: {_fmt(span['first'])} ╪╣┘å╪» {fixes[0].lat:.5f}, {fixes[0].lon:.5f}")
        lines.append(f"╪ó╪«╪▒ ╪▒╪╡╪»: {_fmt(span['last'])} ╪╣┘å╪» {fixes[-1].lat:.5f}, {fixes[-1].lon:.5f}")
        lines.append(
            f"╪º┘ä┘à╪│╪º┘ü╪⌐ ╪╣┘ä┘ë ╪º┘ä┘à╪│╪º╪▒ ╪º┘ä┘à╪▒╪╡┘ê╪»: {dist['track_km']} ┘â┘à ╪╣╪¿╪▒ {dist['fixes_used']} ┘å┘é╪╖╪⌐ "
            f"(╪¡╪│╪º╪¿ ┘ç╪º┘ü╪▒╪│┘è┘å╪¢ ╪º┘ä┘à╪│╪º┘ü╪⌐ ╪º┘ä┘à╪│╪¬┘é┘è┘à╪⌐ ╪¿┘è┘å ╪º┘ä╪╖╪▒┘ü┘è┘å {dist['straight_km']} ┘â┘à)"
        )
        if dist["sparse"]:
            lines.append("╪º┘ä┘à╪│╪º╪▒ ┘à╪¬┘é╪╖╪╣ (┘å┘é╪º╪╖ ┘é┘ä┘è┘ä╪⌐ ╪ú┘ê ┘ü╪¼┘ê╪º╪¬ ╪╖┘ê┘è┘ä╪⌐): ┘ä┘è╪│ ┘à╪│╪º╪▒┘ï╪º ┘â╪º┘à┘ä┘ï╪º.")
        if speed["observations"]:
            lines.append(
                f"╪º┘ä╪│╪▒╪╣╪⌐ ╪º┘ä┘à╪│╪¼┘ä╪⌐: ╪º┘ä╪ú╪»┘å┘ë {speed['min_kn']} ╪╣┘é╪»╪⌐╪î ╪º┘ä╪ú╪╣┘ä┘ë {speed['max_kn']}╪î ╪º┘ä┘à╪¬┘ê╪│╪╖ {speed['mean_kn']} "
                f"({speed['observations']} ┘é╪▒╪º╪í╪⌐╪¢ ┘ä╪º ╪¬┘Å╪┤╪¬┘é ╪│╪▒╪╣╪⌐ ┘à┘å ╪º┘ä┘à┘ê╪º┘é╪╣)"
            )
        else:
            lines.append("┘ä╪º ╪¬┘ê╪¼╪» ┘é┘è┘à ╪│╪▒╪╣╪⌐ ┘à╪│╪¼┘ä╪⌐: ┘ä╪º ╪¬┘Å╪┤╪¬┘é ╪│╪▒╪╣╪⌐ ┘à┘å ╪º┘ä┘à╪│╪º╪▒.")
        if gaps:
            lines.append(f"┘ü╪¼┘ê╪º╪¬ ╪¬╪¬╪¼╪º┘ê╪▓ 6 ╪│╪º╪╣╪º╪¬: {len(gaps)}")
            for g in gaps[:5]:
                lines.append(
                    f"  - ┘à┘å {_fmt(g['before'].at)} ╪Ñ┘ä┘ë {_fmt(g['after'].at)}: {g['minutes'] / 60:.1f} ╪│╪º╪╣╪⌐ "
                    "(┘å┘é╪╡ ╪¿┘è╪º┘å╪º╪¬ AIS ┘ê┘ä┘è╪│ ╪»┘ä┘è┘ä ┘å┘è╪⌐)"
                )
        if visits:
            revisited = S.revisited_locations(fixes, radius_km=1.0)
            lines.append(
                f"┘à┘å╪º╪╖┘é ╪º┘ä╪¿┘é╪º╪í ╪º┘ä┘à╪¬┘à┘è╪▓╪⌐ (1 ┘â┘à): {len(visits)}╪¢ ╪ú╪╣┘è╪»╪¬ ╪▓┘è╪º╪▒╪¬┘ç╪º: {len(revisited)}"
            )
            for v in visits[:8]:
                lines.append(
                    f"  - {v['lat']:.5f}, {v['lon']:.5f} ┘à┘å {_fmt(v['first_at'])} ╪Ñ┘ä┘ë {_fmt(v['last_at'])}"
                )
        lines.append(
            "┘à┘ä╪º╪¡╪╕╪⌐ ╪º┘ä╪¬╪║╪╖┘è╪⌐: ┘ç╪░┘ç ╪╣┘è┘å╪⌐ SSB ┘à╪¡╪»┘ê╪»╪⌐ ┘ê╪¬╪║╪╖┘è╪⌐ AIS ╪║┘è╪▒ ┘à╪¬╪│╪º┘ê┘è╪⌐╪¢ ┘ä┘à ┘è┘Å╪│╪¬┘å╪¬╪¼ ╪ú┘è ┘à┘ê┘é╪╣ ┘ê┘ä┘à ╪¬┘Å┘å╪│╪¿ ╪ú┘è ┘ü╪¼┘ê╪⌐ ╪Ñ┘ä┘ë ╪│╪¿╪¿."
        )
    return "\n".join(lines)


_ST_TRACKED = re.compile(
    r"how many vessels|number of vessels|vessels are tracked|vessels tracked|"
    r"┘â┘à ╪│┘ü┘è┘å╪⌐|╪╣╪»╪» ╪º┘ä╪│┘ü┘å",
    re.IGNORECASE,
)
_ST_TOP = re.compile(r"most (ais )?fix|highest.*(observation|fix)|╪ú┘â╪½╪▒.*(╪│┘ü┘å|┘å┘é╪º╪╖|╪▒╪╡╪»)", re.I)
_ST_FEWEST = re.compile(r"fewest|least (ais )?fix|lowest.*observation|╪ú┘é┘ä", re.I)
_ST_DIST = re.compile(r"distribution|per vessel|┘ä┘â┘ä ╪│┘ü┘è┘å╪⌐|╪¬┘ê╪▓┘è╪╣", re.I)
_ST_RECENT = re.compile(r"recent|last position|latest position|╪¡╪»┘è╪½|╪ó╪«╪▒ ┘à┘ê┘é╪╣", re.I)
_ST_NOT_RECENT = re.compile(r"not reported|no recent|stale|┘ä┘à ╪¬╪¿┘ä╪║|┘ä┘à ╪¬┘Å╪▒╪╡╪»|┘à┘å╪░ ┘ü╪¬╪▒╪⌐", re.I)
_ST_EARLIEST = re.compile(r"earliest|latest observation|first and last|╪ú┘é╪»┘à|╪ú╪¡╪»╪½", re.I)
_ST_DISTINCT = re.compile(r"distinct|unique|┘à┘à┘è╪▓|┘ü╪▒┘è╪»", re.I)
_ST_GAP = re.compile(r"largest gap|biggest gap|largest.*reporting|╪ú┘â╪¿╪▒ ┘ü╪¼┘ê╪⌐", re.I)
_STATS_INTENT = re.compile(
    r"\b(distribution|per vessel)\b|╪¬┘ê╪▓┘è╪╣|┘ä┘â┘ä ╪│┘ü┘è┘å╪⌐|"
    + "|".join(
        p.pattern
        for p in (
            _ST_TRACKED,
            _ST_TOP,
            _ST_FEWEST,
            _ST_DIST,
            _ST_RECENT,
            _ST_NOT_RECENT,
            _ST_EARLIEST,
            _ST_DISTINCT,
            _ST_GAP,
        )
    ),
    re.IGNORECASE,
)


def _name_of(key: str, vessels: list[S.Vessel]) -> str:
    for v in vessels:
        if v.key == key:
            return v.name or key
    return key


def _stats_answer(
    question: str, lang: str, fixes: list[S.Fix], vessels: list[S.Vessel]
) -> str | None:
    """Deterministic corpus-wide vessel statistics, bilingual."""
    agg = S.vessel_aggregates(fixes)
    ar = lang == "ar"

    def name(k: str) -> str:
        return _name_of(k, vessels)

    coverage = (
        f"╪º┘ä╪¬╪║╪╖┘è╪⌐: {agg['fixes']} ┘å┘é╪╖╪⌐ AIS ┘ä┘Ç {agg['vessels']} ╪│┘ü┘è┘å╪⌐ (MMSI ┘à┘à┘è╪▓: {agg['mmsi']})╪¢ "
        f"┘à┘å {_fmt(agg['first'])} ╪Ñ┘ä┘ë {_fmt(agg['last'])}╪¢ ╪º┘ä┘à╪╡╪»╪▒ fixes.csv - ╪╣┘è┘å╪⌐ SSB ┘à╪¡╪»┘ê╪»╪⌐ ┘ê┘ä┘è╪│╪¬ ╪Ñ╪¼┘à╪º┘ä┘è ╪º┘ä┘å╪╕╪º┘à."
        if ar
        else f"Coverage: {agg['fixes']} AIS fixes for {agg['vessels']} vessels "
        f"(distinct MMSI: {agg['mmsi']}); {_fmt(agg['first'])} to {_fmt(agg['last'])}; "
        "source fixes.csv - capped SSB sample, not the upstream totals."
    )
    if _ST_TRACKED.search(question):
        # Two different datasets: the vessel table and the AIS fixes. A count is
        # only meaningful with the dataset it was counted in.
        v_mmsi = len({v.mmsi for v in vessels if v.mmsi})
        v_imo = len({v.imo for v in vessels if v.imo})
        if ar:
            head = (
                f"╪¼╪»┘ê┘ä ╪º┘ä╪│┘ü┘å ╪º┘ä┘à╪¬╪¬╪¿╪╣╪⌐ (╪º┘ä┘à╪╡╪»╪▒ tracked-vessels): {len(vessels)} ╪│╪¼┘ä┘ï╪º╪¢ "
                f"{v_mmsi} MMSI ┘à┘à┘è╪▓╪⌐╪¢ {v_imo} IMO ┘à┘à┘è╪▓╪⌐.\n"
                f"╪¿┘è╪º┘å╪º╪¬ ┘å┘é╪º╪╖ AIS (╪º┘ä┘à╪╡╪»╪▒ fixes.csv): {agg['fixes']} ┘å┘é╪╖╪⌐╪¢ "
                f"{agg['mmsi']} MMSI ┘à┘à┘è╪▓╪⌐╪¢ {agg['vessels']} ╪│┘ü┘è┘å╪⌐ ┘à┘à╪½┘ä╪⌐."
            )
        else:
            head = (
                f"Tracked-vessel table (source tracked-vessels): {len(vessels)} records; "
                f"{v_mmsi} distinct MMSI; {v_imo} distinct IMO.\n"
                f"AIS fixes dataset (source fixes.csv): {agg['fixes']} fixes; "
                f"{agg['mmsi']} distinct MMSI; {agg['vessels']} vessels represented."
            )
        return head + "\n" + coverage
    if _ST_TOP.search(question) or _ST_FEWEST.search(question):
        few = bool(_ST_FEWEST.search(question)) and not _ST_TOP.search(question)
        top = S.rank_vessels(agg["counts"], 5, fewest=few)
        label = ("╪º┘ä╪ú┘é┘ä" if few else "╪º┘ä╪ú┘â╪½╪▒") if ar else ("fewest" if few else "most")
        lines = [
            (f"╪º┘ä╪│┘ü┘å ╪░╪º╪¬ {label} ╪╣╪»╪» ┘å┘é╪º╪╖ AIS:" if ar else f"Vessels with the {label} AIS fixes:")
        ]
        lines += [f"- {name(k)} ({k}): {n}" for k, n in top]
        return "\n".join(lines) + "\n" + coverage
    if _ST_DIST.search(question):
        return (
            (
                (
                    f"╪¬┘ê╪▓┘è╪╣ ┘å┘é╪º╪╖ AIS ┘ä┘â┘ä ╪│┘ü┘è┘å╪⌐: ╪º┘ä╪ú╪»┘å┘ë {agg['per_vessel_min']}╪î ╪º┘ä┘ê╪│┘è╪╖ {agg['per_vessel_median']}╪î "
                    f"╪º┘ä╪ú╪╣┘ä┘ë {agg['per_vessel_max']}╪¢ ╪╣╪»╪» ╪º┘ä╪│┘ü┘å {agg['vessels']}."
                )
                if ar
                else f"Distribution of AIS fixes per vessel: min {agg['per_vessel_min']}, median "
                f"{agg['per_vessel_median']}, max {agg['per_vessel_max']}; {agg['vessels']} vessels."
            )
            + "\n"
            + coverage
        )
    if _ST_RECENT.search(question) or _ST_NOT_RECENT.search(question):
        reference = agg["last"]
        within = 7 * 24 * 3600
        seen = S.last_seen_by_vessel(fixes)
        recent = {
            k: d for k, d in seen.items() if reference and (reference - d).total_seconds() <= within
        }
        if _ST_NOT_RECENT.search(question):
            chosen = {k: d for k, d in seen.items() if k not in recent}
            head = (
                f"╪│┘ü┘å ┘ä┘à ╪¬┘Å╪▒╪╡╪» ╪«┘ä╪º┘ä ╪ó╪«╪▒ 7 ╪ú┘è╪º┘à ┘é╪¿┘ä {_fmt(reference)}: {len(chosen)}"
                if ar
                else f"Vessels not observed in the last 7 days before {_fmt(reference)}: {len(chosen)}"
            )
        else:
            chosen = recent
            head = (
                f"╪│┘ü┘å ╪▒┘Å╪╡╪»╪¬ ╪«┘ä╪º┘ä ╪ó╪«╪▒ 7 ╪ú┘è╪º┘à ┘é╪¿┘ä {_fmt(reference)}: {len(chosen)}"
                if ar
                else f"Vessels observed in the last 7 days before {_fmt(reference)}: {len(chosen)}"
            )
        lines = [head] + [f"- {name(k)}: {_fmt(d)}" for k, d in sorted(chosen.items())[:10]]
        return "\n".join(lines) + "\n" + coverage
    if _ST_EARLIEST.search(question):
        return (
            (
                (f"╪ú┘é╪»┘à ┘å┘é╪╖╪⌐ AIS: {_fmt(agg['first'])}╪¢ ╪ú╪¡╪»╪½ ┘å┘é╪╖╪⌐: {_fmt(agg['last'])}.")
                if ar
                else f"Earliest AIS fix: {_fmt(agg['first'])}; latest: {_fmt(agg['last'])}."
            )
            + "\n"
            + coverage
        )
    if _ST_GAP.search(question):
        gaps = sorted(agg["max_gap_minutes"].items(), key=lambda kv: -kv[1])[:5]
        lines = [
            (
                "╪º┘ä╪│┘ü┘å ╪░╪º╪¬ ╪ú┘â╪¿╪▒ ┘ü╪¼┘ê╪⌐ AIS (╪¿╪º┘ä╪»┘é╪º╪ª┘é):"
                if ar
                else "Vessels with the largest AIS gaps (minutes):"
            )
        ] + [f"- {name(k)}: {m:.0f}" for k, m in gaps]
        return "\n".join(lines) + "\n" + coverage
    if _ST_DISTINCT.search(question):
        imos = {v.imo for v in vessels if v.imo}
        return (
            (
                (
                    f"╪╣┘å╪º╪╡╪▒ ┘à┘à┘è╪▓╪⌐ ┘ü┘è ╪º┘ä╪╣┘è┘å╪⌐: {agg['vessels']} ╪│┘ü┘è┘å╪⌐╪î {agg['mmsi']} MMSI╪î {len(imos)} IMO."
                )
                if ar
                else f"Distinct in the sample: {agg['vessels']} vessels, {agg['mmsi']} MMSI, {len(imos)} IMO."
            )
            + "\n"
            + coverage
        )
    return None


_CROSS_EVENT = re.compile(
    r"events?.{0,40}(associat|linked|related|correlat)|(associat|linked|related).{0,40}events?|"
    r"╪ú╪¡╪»╪º╪½.{0,30}(┘à╪▒╪¬╪¿╪╖|┘à╪¬╪╡┘ä╪⌐)|(┘à╪▒╪¬╪¿╪╖|┘à╪¬╪╡┘ä╪⌐).{0,30}╪ú╪¡╪»╪º╪½",
    re.IGNORECASE,
)
_COORD = re.compile(r"(-?\d{1,3}(?:\.\d+)?)\s*[,;]\s*(-?\d{1,3}(?:\.\d+)?)")
_COORD_CONTEXT = re.compile(r"coordinate|coordinates|lat|lon|╪Ñ╪¡╪»╪º╪½┘è╪º╪¬|╪«╪╖ ╪º┘ä╪╣╪▒╪╢|╪«╪╖ ╪º┘ä╪╖┘ê┘ä", re.I)
_RADIUS = re.compile(
    r"(?:within|radius(?: of)?|inside|╪»╪º╪«┘ä|╪¿┘å╪╡┘ü ┘é╪╖╪▒|╪╣┘ä┘ë ╪¿╪╣╪»|╪╢┘à┘å)\s*(\d+(?:\.\d+)?)\s*"
    r"(km|kilomet(?:er|re)s?|┘â┘à|┘â┘è┘ä┘ê┘à╪¬╪▒)",
    re.IGNORECASE,
)
_BBOX = re.compile(r"bounding box|bbox|rectangle|box\b|┘à╪│╪¬╪╖┘è┘ä|╪╡┘å╪»┘ê┘é|┘à┘å╪╖┘é╪⌐ ┘à╪¡╪»╪»╪⌐", re.IGNORECASE)
_NAMED_AREA = re.compile(
    r"red sea|gulf of suez|suez canal|bab[ -]el[ -]mandeb|mediterranean|egyptian eez|"
    r"╪º┘ä╪¿╪¡╪▒ ╪º┘ä╪ú╪¡┘à╪▒|╪«┘ä┘è╪¼ ╪º┘ä╪│┘ê┘è╪│|┘é┘å╪º╪⌐ ╪º┘ä╪│┘ê┘è╪│|╪¿╪º╪¿ ╪º┘ä┘à┘å╪»╪¿|╪º┘ä╪¿╪¡╪▒ ╪º┘ä┘à╪¬┘ê╪│╪╖|╪º┘ä┘à┘å╪╖┘é╪⌐ ╪º┘ä╪º┘é╪¬╪╡╪º╪»┘è╪⌐ ╪º┘ä┘à╪╡╪▒┘è╪⌐",
    re.IGNORECASE,
)
_PROXIMITY = re.compile(
    r"near each other|proximity|close to each other|╪¿╪º┘ä┘é╪▒╪¿ ┘à┘å ╪¿╪╣╪╢|┘é╪▒╪¿ ╪¿╪╣╪╢┘ç╪º", re.IGNORECASE
)


def _coords(question: str) -> list[tuple[float, float]]:
    """Validated coordinate pairs; bare integer pairs only with coordinate context."""
    out: list[tuple[float, float]] = []
    context = bool(_COORD_CONTEXT.search(question))
    for m in _COORD.finditer(question):
        lat, lon = float(m.group(1)), float(m.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if "." not in m.group(1) and "." not in m.group(2) and not context:
            continue  # likely a date or a count, not a coordinate
        out.append((lat, lon))
    return out


def _geo_answer(
    question: str,
    lang: str,
    fixes: list[S.Fix],
    start: datetime | None,
    end: datetime | None,
    label: str,
) -> tuple[str, str] | None:
    """Deterministic geographic answer: (text, sql). Never invents a boundary."""
    ar = lang == "ar"
    pts = _coords(question)
    pool = S.ordered(S.in_range(fixes, start, end))
    if not pool or not pts:
        return None
    if _BBOX.search(question) and len(pts) >= 2:
        (a_lat, a_lon), (b_lat, b_lon) = pts[0], pts[1]
        lat0, lat1 = sorted((a_lat, b_lat))
        lon0, lon1 = sorted((a_lon, b_lon))
        sel = S.in_bbox(pool, lat0, lon0, lat1, lon1)
        what = (
            f"╪º┘ä┘à┘å╪╖┘é╪⌐: ╪«╪╖ ╪╣╪▒╪╢ {lat0}..{lat1}╪î ╪«╪╖ ╪╖┘ê┘ä {lon0}..{lon1}"
            if ar
            else f"Box: lat {lat0}..{lat1}, lon {lon0}..{lon1}"
        )
        sql = (
            f"SELECT * FROM fixes WHERE lat BETWEEN {lat0} AND {lat1} "
            f"AND lon BETWEEN {lon0} AND {lon1}"
        )
    else:
        m = _RADIUS.search(question)
        if not m:
            return None
        radius = float(m.group(1))
        lat, lon = pts[0]
        sel = S.within_radius(pool, lat, lon, radius)
        what = (
            f"╪»╪º╪ª╪▒╪⌐ ┘å╪╡┘ü ┘é╪╖╪▒┘ç╪º {radius} ┘â┘à ╪¡┘ê┘ä {lat}, {lon}"
            if ar
            else f"Within {radius} km of {lat}, {lon}"
        )
        sql = f"SELECT * FROM fixes WHERE ... haversine <= {radius} around ({lat}, {lon})"
    by_vessel: dict[str, int] = {}
    for f in sel:
        by_vessel[f.vessel_key] = by_vessel.get(f.vessel_key, 0) + 1
    span = S.time_span(sel)
    head = (
        f"{what}: {len(sel)} ┘å┘é╪╖╪⌐ AIS ┘à┘å {len(by_vessel)} ╪│┘ü┘è┘å╪⌐"
        if ar
        else f"{what}: {len(sel)} AIS fixes from {len(by_vessel)} vessels"
    )
    lines = [head]
    if sel:
        lines.append(
            (
                f"┘à┘å {_fmt(span['first'])} ╪Ñ┘ä┘ë {_fmt(span['last'])}╪¢ ╪º┘ä┘ü╪¬╪▒╪⌐ ╪º┘ä┘à╪╖┘ä┘ê╪¿╪⌐: {label}"
                if ar
                else f"{_fmt(span['first'])} to {_fmt(span['last'])}; requested period: {label}"
            )
        )
        lines += [f"- {k}: {n}" for k, n in sorted(by_vessel.items(), key=lambda kv: -kv[1])[:8]]
    lines.append(
        "┘à┘ä╪º╪¡╪╕╪⌐: ╪º┘ä╪Ñ╪¡╪»╪º╪½┘è╪º╪¬ ┘ç┘è ┘à┘ê╪º┘é╪╣ AIS ╪º┘ä┘à╪│╪¼┘ä╪⌐╪¢ ┘ä╪º ┘è┘Å╪│╪¬┘å╪¬╪¼ ┘à┘å┘ç╪º ╪ú┘è ╪¡╪» ╪¿╪¡╪▒┘è ╪▒╪│┘à┘è."
        if ar
        else "Note: these are stored AIS positions; no official maritime boundary is inferred."
    )
    return "\n".join(lines), sql


_VESSEL_DATASET_FAMILIES = {
    "vessels",
    "vessel_events",
    "area_contacts",
    "area_sweeps",
    "ship_sightings",
    "ais_contacts",
    "screening_alert_state",
    "vessel_tracks",
    "observations/ship",
}


_NOT_INGESTED_Q = re.compile(
    r"not ingested|not indexed|not included|missing|╪║┘è╪▒ ╪º┘ä┘à╪»╪▒╪¼╪⌐|╪║┘è╪▒ ┘à╪»╪▒╪¼╪⌐|╪║┘è╪▒ ┘à╪╢┘à┘å╪⌐|╪º┘ä┘à┘ü┘é┘ê╪»╪⌐|╪║┘è╪▒ ╪º┘ä┘à╪¬╪º╪¡╪⌐",
    re.IGNORECASE,
)
_DERIVED_Q = re.compile(r"derived|export|┘à╪┤╪¬┘é╪⌐|╪¬╪╡╪»┘è╪▒", re.IGNORECASE)
_DUPLICATES_Q = re.compile(r"duplicat|redundant|┘à┘â╪▒╪▒|┘à┘â╪▒╪▒╪⌐|╪º┘ä╪¬┘â╪▒╪º╪▒", re.IGNORECASE)
_OPERATIONAL_Q = re.compile(
    r"operational|source runs|collection job|╪¬╪┤╪║┘è┘ä┘è╪⌐|┘ê╪╕╪º╪ª┘ü ╪º┘ä╪¼┘à╪╣|╪¡╪º┘ä╪⌐ ╪º┘ä╪¼┘à╪╣", re.IGNORECASE
)


def _inventory_view(question: str) -> str:
    if _VESSEL_TOPIC.search(question):
        return "vessel"
    if _NOT_INGESTED_Q.search(question):
        return "not_ingested"
    if _DERIVED_Q.search(question):
        return "derived"
    if _DUPLICATES_Q.search(question):
        return "duplicates"
    if _OPERATIONAL_Q.search(question):
        return "operational"
    return "all"


_STATUS = {
    "ingested": ("ingested", "┘à┘Å╪»╪▒╪¼╪⌐"),
    "not_ingested": ("not ingested", "╪║┘è╪▒ ┘à┘Å╪»╪▒╪¼╪⌐"),
    "derived": ("derived export", "╪¬╪╡╪»┘è╪▒ ┘à╪┤╪¬┘é"),
    "operational": ("operational metadata", "╪¿┘è╪º┘å╪º╪¬ ╪¬╪┤╪║┘è┘ä┘è╪⌐"),
}


def _entry_line(e: dict[str, Any], lang: str) -> str:
    ar = lang == "ar"
    desc = (e.get("dataset_name_ar") if ar else e.get("dataset_name_en")) or e["dataset_id"]
    st_en, st_ar = _STATUS.get(
        e["ingestion_status"], (e["ingestion_status"], e["ingestion_status"])
    )
    st = st_ar if ar else st_en
    ing = e.get("ingested_count") or 0
    avail = e.get("available_count")
    src = e.get("source_total")
    langs = sorted(e.get("language_ingested") or []) or (
        sorted(e["language"]) if isinstance(e.get("language"), dict) else []
    )
    if ar:
        s = f"- {e['dataset_id']} - {desc}: {ing} ┘à┘Å╪»╪▒╪¼╪⌐"
        if avail is not None:
            s += f" ┘à┘å {avail} ┘à╪¬╪º╪¡╪⌐ ┘ü┘è ╪º┘ä╪╣┘è┘å╪⌐"
        if src:
            s += f" (╪Ñ╪¼┘à╪º┘ä┘è ╪º┘ä┘à╪╡╪»╪▒ {src})"
        s += f" [{st}]"
        if langs:
            s += f"╪¢ ╪º┘ä┘ä╪║╪º╪¬: {', '.join(langs)}"
        if e.get("duplicate_of") and e["ingestion_status"] == "derived":
            s += f"╪¢ ┘à╪┤╪¬┘é ┘à┘å {e['duplicate_of']}"
        return s
    s = f"- {e['dataset_id']} - {desc}: {ing} ingested"
    if avail is not None:
        s += f" of {avail} available in the sample"
    if src:
        s += f" (upstream {src})"
    s += f" [{st}]"
    if langs:
        s += f"; languages: {', '.join(langs)}"
    if e.get("duplicate_of") and e["ingestion_status"] == "derived":
        s += f"; derived from {e['duplicate_of']}"
    return s


def _dataset_answer(entries: list[dict[str, Any]], lang: str, view: str = "all") -> str:
    """Deterministic inventory answer. ``view``: all|vessel|not_ingested|derived|duplicates|operational."""
    ar = lang == "ar"
    titles = {
        "all": (
            "┘à╪«╪▓┘ê┘å ┘à╪¼┘à┘ê╪╣╪º╪¬ ╪¿┘è╪º┘å╪º╪¬ SSB: ┘à╪º ┘ç┘ê ┘à┘Å╪»╪▒╪¼ ┘ê┘à╪º ┘ç┘ê ┘à╪¬╪º╪¡ ┘ê╪║┘è╪▒ ┘à┘Å╪»╪▒╪¼ (┘à┘å ┘ü┘ç╪▒╪│ ╪º┘ä╪¿┘è╪º┘å╪º╪¬ ┘ê┘à╪│╪¬┘å╪»╪º╪¬ ┘é╪º╪╣╪»╪⌐ ╪º┘ä┘à╪╣╪▒┘ü╪⌐):"
            if ar
            else "SSB dataset inventory: what is ingested and what is available but not ingested "
            "(from the dataset catalogue and the document registry):"
        ),
        "vessel": (
            "┘à╪¼┘à┘ê╪╣╪º╪¬ ╪¿┘è╪º┘å╪º╪¬ SSB ╪º┘ä┘à╪¬╪╣┘ä┘é╪⌐ ╪¿╪º┘ä╪│┘ü┘å:" if ar else "SSB datasets related to vessels:"
        ),
        "not_ingested": (
            "┘à╪¼┘à┘ê╪╣╪º╪¬ ╪¿┘è╪º┘å╪º╪¬ SSB ╪º┘ä┘à╪¬╪º╪¡╪⌐ ┘ü┘è ╪º┘ä╪╣┘è┘å╪⌐ ┘ê╪║┘è╪▒ ┘à┘Å╪»╪▒╪¼╪⌐:"
            if ar
            else "SSB datasets available in the sample but NOT ingested:"
        ),
        "derived": (
            "┘à┘ä┘ü╪º╪¬ SSB ╪º┘ä┘à╪┤╪¬┘é╪⌐ (┘ä┘è╪│╪¬ ╪¿┘è╪º┘å╪º╪¬ ┘à╪│╪¬┘é┘ä╪⌐):"
            if ar
            else "SSB derived exports (not independent data):"
        ),
        "duplicates": ("┘à┘ä┘ü╪º╪¬ SSB ╪º┘ä┘à┘â╪▒╪▒╪⌐ ╪ú┘ê ╪º┘ä╪¼╪▓╪ª┘è╪⌐:" if ar else "SSB duplicate or subset files:"),
        "operational": (
            "╪¿┘è╪º┘å╪º╪¬ SSB ╪º┘ä╪¬╪┤╪║┘è┘ä┘è╪⌐ (┘à┘å┘ü╪╡┘ä╪⌐ ╪╣┘å ╪º┘ä╪º╪│╪¬╪▒╪¼╪º╪╣ ╪º┘ä╪╣╪º╪»┘è):"
            if ar
            else "SSB operational metadata (kept out of ordinary retrieval):"
        ),
    }
    lines = [titles.get(view, titles["all"])]
    if view == "all":
        group = [e for e in entries if e["ingestion_status"] == "ingested"]
        if group:
            lines.append("┘à┘Å╪»╪▒╪¼╪⌐:" if ar else "Ingested:")
            lines += [_entry_line(e, lang) for e in group]
        not_ing = [e for e in entries if e["ingestion_status"] == "not_ingested"]
        lines.append(
            (f"╪║┘è╪▒ ┘à┘Å╪»╪▒╪¼╪⌐ ({len(not_ing)}): " if ar else f"Not ingested ({len(not_ing)}): ")
            + ", ".join(e["dataset_id"] for e in not_ing)
        )
        der = [e for e in entries if e["ingestion_status"] == "derived"]
        if der:
            lines.append(
                (f"┘à┘ä┘ü╪º╪¬ ┘à╪┤╪¬┘é╪⌐ ({len(der)}): " if ar else f"Derived exports ({len(der)}): ")
                + ", ".join(f"{e['dataset_id']} ({e.get('available_count')})" for e in der)
            )
        dup = [
            e
            for e in entries
            if e.get("duplicate_of") and e.get("source_type") == "record_collection"
        ]
        if dup:
            lines.append(
                (
                    f"┘à┘ä┘ü╪º╪¬ ┘à┘â╪▒╪▒╪⌐ ({len(dup)}): ┘å╪│╪« JSONL ┘ä┘â┘ä ┘à╪¼┘à┘ê╪╣╪⌐ ┘ç┘è ┘å╪│╪« ┘à╪╖╪º╪¿┘é╪⌐ ┘à┘å documents.jsonl╪î ┘ä╪º ╪¬┘Å╪»╪▒╪¼ ┘à╪▒╪¬┘è┘å."
                    if ar
                    else f"Duplicate files ({len(dup)}): the per-category JSONL copies are exact copies "
                    "of documents.jsonl and are not ingested twice."
                )
            )
        ops = [e for e in entries if e["ingestion_status"] == "operational"]
        if ops:
            lines.append(
                (f"╪¬╪┤╪║┘è┘ä┘è╪⌐ ({len(ops)}): " if ar else f"Operational ({len(ops)}): ")
                + ", ".join(e["dataset_id"] for e in ops)
                + (
                    " - ┘à╪«╪▓┘å╪⌐ ┘ê┘ä┘è╪│╪¬ ┘à╪╣╪▒┘ü╪⌐ ┘ä┘ä┘à╪│╪¬╪«╪»┘à."
                    if ar
                    else " - stored, not offered as knowledge."
                )
            )
    else:
        if view == "vessel":
            sel = [e for e in entries if e["dataset_id"].split("/")[0] in _VESSEL_DATASET_FAMILIES]
        elif view == "duplicates":
            sel = [e for e in entries if e.get("duplicate_of")]
        else:
            sel = [e for e in entries if e["ingestion_status"] == view]
        if not sel:
            lines.append("- ┘ä╪º ╪¬┘ê╪¼╪»" if ar else "- none")
        lines += [_entry_line(e, lang) for e in sel]
    lines.append(
        (
            "╪º┘ä┘à╪╡╪»╪▒: dataset_catalog.json ╪º┘ä┘à┘ê┘ä╪» ┘à┘å manifest.json ┘êdocuments.jsonl╪î ┘à╪╣ ╪│╪¼┘ä ╪º┘ä┘à╪│╪¬┘å╪»╪º╪¬ ╪º┘ä╪¡┘è. "
            "╪º┘ä╪ú╪╣╪»╪º╪» ╪ú╪╣╪»╪º╪» ╪º┘ä╪╣┘è┘å╪⌐ ┘ê┘ä┘è╪│╪¬ ╪Ñ╪¼┘à╪º┘ä┘è ┘å╪╕╪º┘à SSB ╪º┘ä╪ú╪╡┘ä┘è."
            if ar
            else "Provenance: dataset_catalog.json generated from manifest.json and documents.jsonl, "
            "merged with the live document registry. Counts are SAMPLE counts, never the upstream "
            "SSB totals."
        )
    )
    return "\n".join(lines)


def compute(
    question: str, lang: str, roles: list[int], session: Session, storage: LocalStorage
) -> SsbResult | None:
    """Deterministic SSB answer for a recognised question, else ``None``."""
    if _DATASET_QUESTION.search(question):
        entries = dataset_inventory(session, roles)
        if entries:
            view = _inventory_view(question)
            return SsbResult(
                _dataset_answer(entries, lang, view),
                "inventory: dataset_catalog.json + SELECT document_key, file_metadata "
                "FROM documents WHERE document_key LIKE 'ssb:%' AND deleted_at IS NULL",
                "dataset_catalog.json",
                "",
                "",
                "",
            )
    tables = load_ssb_tables(session, roles, storage)
    if _EVENT_COUNT.search(question) and _COUNT.search(question) and "events" in tables:
        rows = tables["events"]["rows"]
        kind = _match_event_kind(question, rows)
        res = S.count_events(rows, kind)
        if kind:
            text = (
                f"Vessel events of type {kind}: {res['count']} (SSB sample)"
                if lang == "en"
                else f"╪ú╪¡╪»╪º╪½ ╪º┘ä╪│┘ü┘å ┘à┘å ┘å┘ê╪╣ {kind}: {res['count']} (╪╣┘è┘å╪⌐ SSB)"
            )
        else:
            top = ", ".join(f"{k}: {n}" for k, n in list(res["by_kind"].items())[:10])
            text = (
                f"Vessel events in the SSB sample ({res['count']}): {top}"
                if lang == "en"
                else f"╪ú╪¡╪»╪º╪½ ╪º┘ä╪│┘ü┘å ┘ü┘è ╪╣┘è┘å╪⌐ SSB ({res['count']}): {top}"
            )
        sql = "SELECT kind, count(*) FROM vessel_events GROUP BY kind" + (
            f" HAVING kind = '{kind}'" if kind else ""
        )
        ev = tables["events"]
        return SsbResult(
            text, sql, ev["file_name"], ev["version_id"], ev["document_id"], ev["sheet"] or ""
        )
    if "fixes" in tables and _STATS_INTENT.search(question):
        fixes_all = S.parse_fixes(tables["fixes"]["rows"])
        vessels_all = _vessels(tables)
        named, _c = _find_vessel(question, vessels_all)
        if named is None and fixes_all:
            text = _stats_answer(question, lang, fixes_all, vessels_all)
            if text:
                fx = tables["fixes"]
                return SsbResult(
                    text,
                    "aggregate over fixes (count, rank, gaps, coverage)",
                    fx["file_name"],
                    fx["version_id"],
                    fx["document_id"],
                    fx["sheet"] or "",
                )
    intent = _intent(question)
    if intent is None:
        return None
    if "fixes" not in tables:
        return None
    fixes_all = S.parse_fixes(tables["fixes"]["rows"])
    if not fixes_all:
        return None
    vessels = _vessels(tables)
    vessel, candidates = _find_vessel(question, vessels)
    fx = tables["fixes"]
    if (_BBOX.search(question) or _RADIUS.search(question)) and not _coords(question):
        msg = (
            "The coordinates are missing or invalid: give latitude -90..90 and "
            'longitude -180..180, e.g. "within 10 km of 27.5, 33.0".'
            if lang == "en"
            else "╪º┘ä╪Ñ╪¡╪»╪º╪½┘è╪º╪¬ ┘å╪º┘é╪╡╪⌐ ╪ú┘ê ╪║┘è╪▒ ╪╡╪¡┘è╪¡╪⌐: ╪«╪╖ ╪º┘ä╪╣╪▒╪╢ -90..90 ┘ê╪«╪╖ ╪º┘ä╪╖┘ê┘ä -180..180╪î "
            '┘à╪½┘ä "╪»╪º╪«┘ä 10 ┘â┘à ┘à┘å 27.5, 33.0".'
        )
        return SsbResult(
            msg,
            "coordinate validation",
            fx["file_name"],
            fx["version_id"],
            fx["document_id"],
            fx["sheet"] or "",
        )
    area = _NAMED_AREA.search(question)
    if area and not _coords(question):
        msg = (
            f"No documented boundary geometry is available for {area.group(0)}: give a "
            "bounding box or a radius around coordinates."
            if lang == "en"
            else f"┘ä╪º ╪¬┘ê╪¼╪» ╪¡╪»┘ê╪» ┘à┘ê╪½┘é╪⌐ ┘ä┘à┘å╪╖┘é╪⌐ {area.group(0)}: ╪ú╪╣╪╖┘É ┘à╪│╪¬╪╖┘è┘ä┘ï╪º ┘à╪¡╪»╪»┘ï╪º ╪ú┘ê ┘å╪╡┘ü ┘é╪╖╪▒ ╪¡┘ê┘ä ╪Ñ╪¡╪»╪º╪½┘è╪º╪¬."
        )
        return SsbResult(
            msg,
            "geographic boundary unavailable",
            fx["file_name"],
            fx["version_id"],
            fx["document_id"],
            fx["sheet"] or "",
        )
    if (_BBOX.search(question) or _RADIUS.search(question)) and _coords(question):
        start, end, label, _problem = _period(question, fixes_all)
        pool = fixes_all
        if vessel is not None:
            pool = [
                f
                for f in fixes_all
                if f.vessel_key == vessel.key or (vessel.mmsi and f.mmsi == vessel.mmsi)
            ]
        geo = _geo_answer(question, lang, pool, start, end, label)
        if geo is not None:
            fx = tables["fixes"]
            return SsbResult(
                geo[0],
                geo[1],
                fx["file_name"],
                fx["version_id"],
                fx["document_id"],
                fx["sheet"] or "",
            )
    if _PROXIMITY.search(question):
        fx = tables["fixes"]
        if len(candidates) < 2:
            msg = (
                "Name two vessels (MMSI, IMO or exact name) to compare their positions in time."
                if lang == "en"
                else "╪º╪░┘â╪▒ ╪│┘ü┘è┘å╪¬┘è┘å (MMSI ╪ú┘ê IMO ╪ú┘ê ╪º┘ä╪º╪│┘à ╪º┘ä╪»┘é┘è┘é) ┘ä┘à┘é╪º╪▒┘å╪⌐ ┘à┘ê╪º┘é╪╣┘ç┘à╪º ╪º┘ä╪▓┘à┘å┘è╪⌐."
            )
            return SsbResult(
                msg,
                "vessel-proximity",
                fx["file_name"],
                fx["version_id"],
                fx["document_id"],
                fx["sheet"] or "",
            )
        a, b = candidates[0], candidates[1]
        fa = [f for f in fixes_all if f.vessel_key == a.key or (a.mmsi and f.mmsi == a.mmsi)]
        fb = [f for f in fixes_all if f.vessel_key == b.key or (b.mmsi and f.mmsi == b.mmsi)]
        pairs = S.vessel_proximity(fa, fb, max_delta_minutes=30, radius_km=2)
        head = (
            f"Compared {a.name or a.key} and {b.name or b.key}: {len(pairs)} position pairs "
            "within 30 minutes and 2 km."
            if lang == "en"
            else f"┘à┘é╪º╪▒┘å╪⌐ {a.name or a.key} ┘ê{b.name or b.key}: {len(pairs)} ╪▓┘ê╪¼┘ï╪º ┘à┘å ╪º┘ä┘à┘ê╪º┘é╪╣ "
            "╪«┘ä╪º┘ä 30 ╪»┘é┘è┘é╪⌐ ┘ê2 ┘â┘à."
        )
        lines = [head]
        for pr in pairs[:5]:
            lines.append(
                f"- {_fmt(pr['a'].at)} / {_fmt(pr['b'].at)}: {pr['minutes']} min, {pr['km']} km"
            )
        lines.append(
            "Note: matching by time and distance is a possible association, not proof of the "
            "same contact or identity."
            if lang == "en"
            else "┘à┘ä╪º╪¡╪╕╪⌐: ╪º┘ä╪¬╪╖╪º╪¿┘é ╪º┘ä╪▓┘à┘å┘è ┘ê╪º┘ä┘à┘â╪º┘å┘è ╪º╪▒╪¬╪¿╪º╪╖ ┘à╪¡╪¬┘à┘ä ┘ê┘ä┘è╪│ ╪»┘ä┘è┘ä┘ï╪º ╪╣┘ä┘ë ┘ê╪¡╪»╪⌐ ╪º┘ä┘ç┘ê┘è╪⌐ ╪ú┘ê ╪º┘ä╪¼┘ç╪⌐."
        )
        return SsbResult(
            "\n".join(lines),
            "proximity join on fixes",
            fx["file_name"],
            fx["version_id"],
            fx["document_id"],
            fx["sheet"] or "",
        )
    if vessel is None and candidates:
        names = ", ".join(sorted({c.name or c.key for c in candidates})[:6])
        text = (
            f"Several vessels match: {names}. Say which one (MMSI, IMO or exact name)."
            if lang == "en"
            else f"╪╣╪»╪⌐ ╪│┘ü┘å ╪¬╪╖╪º╪¿┘é: {names}. ╪¡╪»╪» ╪ú┘è┘ç╪º (MMSI ╪ú┘ê IMO ╪ú┘ê ╪º┘ä╪º╪│┘à ╪º┘ä╪»┘é┘è┘é)."
        )
        return SsbResult(
            text,
            "vessel-identity",
            "tracked-vessels.csv",
            tables["vessels"]["version_id"],
            tables["vessels"]["document_id"],
            "",
        )
    if vessel is None:
        return None
    fixes_vessel = [
        f
        for f in fixes_all
        if f.vessel_key == vessel.key or (vessel.mmsi and f.mmsi == vessel.mmsi)
    ]
    start, end, label, problem = _period(question, fixes_vessel)
    if problem:
        text = (
            f"Cannot resolve the period: {problem}."
            if lang == "en"
            else f"┘ä╪º ┘è┘à┘â┘å ╪¬╪¡╪»┘è╪» ╪º┘ä┘ü╪¬╪▒╪⌐: {problem}."
        )
        return SsbResult(
            text,
            "period",
            tables["fixes"]["file_name"],
            tables["fixes"]["version_id"],
            tables["fixes"]["document_id"],
            tables["fixes"]["sheet"] or "",
        )
    if _CROSS_EVENT.search(question) and "events" in tables:
        ev_rows = tables["events"]["rows"]
        matched = [
            e
            for e in ev_rows
            if str(e.get("vessel_key") or "") == vessel.key
            or (vessel.mmsi and str(e.get("mmsi") or "") == vessel.mmsi)
        ]
        no_key = sum(1 for e in ev_rows if not (e.get("vessel_key") or e.get("mmsi")))
        lines = [
            (
                f"Vessel events for {vessel.name or vessel.key} ({vessel.key}) matched by the "
                f"exact identifier: {len(matched)}"
                if lang == "en"
                else f"╪ú╪¡╪»╪º╪½ ╪º┘ä╪│┘ü┘è┘å╪⌐ {vessel.name or vessel.key} ({vessel.key}) ╪º┘ä┘à╪╖╪º╪¿┘é╪⌐ ╪¿╪º┘ä┘à╪╣╪▒┘æ┘ü ╪º┘ä╪»┘é┘è┘é: {len(matched)}"
            )
        ]
        for e in matched[:8]:
            at = S.parse_time(e.get("occurred_at"))
            near = (
                len([f for f in fixes_vessel if abs((f.at - at).total_seconds()) <= 6 * 3600])
                if at
                else 0
            )
            lines.append(
                f"- {e.get('kind')} at {_fmt(at)}: {near} AIS fixes within +/-6 h"
                if lang == "en"
                else f"- {e.get('kind')} ┘ü┘è {_fmt(at)}: {near} ┘å┘é╪╖╪⌐ AIS ╪«┘ä╪º┘ä ┬▒6 ╪│╪º╪╣╪º╪¬"
            )
        lines.append(
            (
                f"Events without vessel_key/MMSI: {no_key}. The identifier match is exact; the "
                "time-window count is only a possible association, not a causal link."
            )
            if lang == "en"
            else (
                f"╪ú╪¡╪»╪º╪½ ╪¿┘ä╪º vessel_key/MMSI: {no_key}. ┘à╪╖╪º╪¿┘é╪⌐ ╪º┘ä┘à╪╣╪▒┘æ┘ü ╪»┘é┘è┘é╪⌐╪¢ ╪ú┘à╪º ╪º┘ä╪╣╪» ╪«┘ä╪º┘ä ┘å╪º┘ü╪░╪⌐ "
                "╪▓┘à┘å┘è╪⌐ ┘ü┘ç┘ê ╪º╪▒╪¬╪¿╪º╪╖ ┘à╪¡╪¬┘à┘ä ┘ê┘ä┘è╪│ ╪╣┘ä╪º┘é╪⌐ ╪│╪¿╪¿┘è╪⌐."
            )
        )
        # Name-based associations are labelled as such - a name is never identity.
        sightings = (tables.get("sightings") or {}).get("rows") or []
        possible = name_associations(vessel, sightings, fixes_vessel)
        lines.append(
            (
                f"Possible name-based associations (NOT identity): {len(possible)} ship "
                f'sightings mention "{vessel.name}".'
            )
            if lang == "en"
            else (
                f"╪º╪▒╪¬╪¿╪º╪╖╪º╪¬ ┘à╪¡╪¬┘à┘ä╪⌐ ╪¿╪º┘ä╪º╪│┘à (┘ê┘ä┘è╪│╪¬ ┘ç┘ê┘è╪⌐ ┘à╪ñ┘â╪»╪⌐): {len(possible)} ┘à╪┤╪º┘ç╪»╪⌐ ╪│┘ü┘è┘å╪⌐ ╪¬╪░┘â╪▒ "
                f'"{vessel.name}".'
            )
        )
        for r in possible[:5]:
            lines.append(
                (
                    f"- {r['ship']} at {r['place']} ({_fmt(r['at'])}), record {r['id']}: "
                    f"{r['fixes_within_window']} AIS fixes within +/-6 h "
                    f"(method: {r['method']}, confidence: {r['confidence']})"
                )
                if lang == "en"
                else (
                    f"- {r['ship']} ┘ü┘è {r['place']} ({_fmt(r['at'])})╪î ╪º┘ä╪│╪¼┘ä {r['id']}: "
                    f"{r['fixes_within_window']} ┘å┘é╪╖╪⌐ AIS ╪«┘ä╪º┘ä ┬▒6 ╪│╪º╪╣╪º╪¬ "
                    f"(╪º┘ä╪╖╪▒┘è┘é╪⌐: {r['method']}╪î ╪º┘ä╪½┘é╪⌐: {r['confidence']})"
                )
            )
        ev = tables["events"]
        return SsbResult(
            "\n".join(lines),
            f"SELECT * FROM vessel_events WHERE vessel_key = '{vessel.key}'",
            ev["file_name"],
            ev["version_id"],
            ev["document_id"],
            ev["sheet"] or "",
        )
    fixes = S.ordered(S.in_range(fixes_vessel, start, end))
    sql = (
        f"SELECT * FROM fixes WHERE vessel_key = '{vessel.key}'"
        + (f" AND at >= '{start.isoformat()}'" if start else "")
        + (f" AND at < '{end.isoformat()}'" if end else "")
        + " ORDER BY at"
    )
    if intent in (
        "movement",
        "first_last",
        "count",
        "distance",
        "speed",
        "gaps",
        "visited",
        "activity",
    ):
        text = _history_answer(vessel, fixes, start, end, label, lang)
        if intent == "activity" and fixes:
            acts = S.activity_by_day(fixes)
            text += (
                "\n"
                + ("Fixes per day: " if lang == "en" else "╪º┘ä┘å┘é╪º╪╖ ┘ä┘â┘ä ┘è┘ê┘à: ")
                + ", ".join(f"{d}: {n}" for d, n in acts.items())
            )
        if intent == "count":
            head = "Number of AIS fixes: " if lang == "en" else "╪╣╪»╪» ┘å┘é╪º╪╖ AIS: "
            text = head + str(len(fixes)) + "\n" + text
        return SsbResult(
            text,
            sql,
            tables["fixes"]["file_name"],
            tables["fixes"]["version_id"],
            tables["fixes"]["document_id"],
            tables["fixes"]["sheet"] or "",
        )
    return None
