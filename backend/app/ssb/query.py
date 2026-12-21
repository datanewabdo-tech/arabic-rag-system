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

import json
import math
import re
from collections import Counter, defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.db.models import Chunk, Document, DocumentRole, DocumentVersion, TableRecord
from app.generation.answer_state import (
    CAUSE_NOT_RECORDED,
    CONFLICTING_IDENTITY,
    NO_MATCH,
    NOT_INGESTED,
    NOT_PERMITTED,
    OUT_OF_COVERAGE,
    RELATIONSHIP_UNESTABLISHED,
)
from app.ingestion.stages.tables import duckdb_key
from app.services.rbac import ssb_role_ids
from app.services.storage import LocalStorage
from app.ssb import structured as S
from app.ssb.inventory import imo_check_digit, normalize_mmsi, western_digits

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
    "يناير": 1,
    "فبراير": 2,
    "مارس": 3,
    "أبريل": 4,
    "ابريل": 4,
    "مايو": 5,
    "يونيو": 6,
    "يوليو": 7,
    "أغسطس": 8,
    "اغسطس": 8,
    "سبتمبر": 9,
    "أكتوبر": 10,
    "اكتوبر": 10,
    "نوفمبر": 11,
    "ديسمبر": 12,
}

_INTENTS = (
    (
        "movement",
        r"movement|history|track|route|trajectory|positions?|where was|where is|"
        r"حركة|تحرك|سجل|تتبع|مسار|أين|اين|مواقع|المواقع",
    ),
    ("first_last", r"\bfirst\b|\blast\b|\blatest\b|most recent|أول|آخر|اول|اخر|أحدث|احدث"),
    (
        "count",
        r"how many.{0,25}(fix|position)|number of (fix|position)|fix(es)? count|"
        r"كم عدد|عدد النقاط",
    ),
    ("distance", r"distance|مسافة"),
    ("speed", r"\bspeed\b|\bsog\b|السرعة"),
    ("gaps", r"\bgap|gaps|انقطاع|فجوة|فجوات"),
    ("visited", r"visit|revisit|return|previously|زار|سبق|عادت|عاد"),
    ("sighting", r"sighting|mention|مشاهدة|ذكر"),
    ("nearby", r"nearby|proximity|close to|قريب|بالقرب"),
    ("activity", r"activity|per day|by day|daily|النشاط|يومي|اليومية"),
    # these pass the intent gate; the geo/proximity/cross branches decide the answer
    (
        "geo",
        r"bounding box|\bbbox\b|\bwithin\s+\d|radius|\d+\s*km\b|red sea|gulf of suez|"
        r"suez canal|bab[ -]el|mediterranean|نصف قطر|دائرة|البحر الأحمر|خليج|قناة السويس|باب المندب",
    ),
    ("proximity", r"near each other|close to each other|بالقرب من بعض|قرب بعضها"),
    ("cross", r"associated with|linked to|related to|مرتبط|متصلة"),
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
    #: Explicit answer state (app.generation.answer_state) when the answer is limited.
    answer_state: str = ""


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
    r"source runs|collection job|"
    r"مجموعات البيانات|غير مُدرجة|غير مدرجة|مشتقة|مكررة|تشغيلية)\b"
    r"|\b(which|what)\s+(ssb\s+)?(datasets?|data sets?)\b"
    r"|\bwhat data is available\b"
    r"|\bnot ingested\b|\bnot indexed\b"
    r"|ما هي (مجموعات )?البيانات|البيانات المتاحة في قاعدة|قاعدة المعرفة",
    re.IGNORECASE,
)
# A named vessel or a content/count question about a dataset's records is not an
# inventory request (e.g. "what data is available for MSC LEA II?" / "how many vessels
# are represented in the AIS fixes dataset?").
_VESSEL_NAMED = re.compile(
    r"\b(?i:mmsi|imo)\s*[:#]?\s*\d+\b|\b\d{7,9}\b|"
    r"\b(?!SSB\b|AIS\b|MMSI\b|IMO\b|GPS\b|GNSS\b|CSV\b|JSON\b|PDF\b|DOC\b)"
    r"[A-Z]{2,}(?:[A-Z0-9 -]*[A-Z0-9])?\b"
)
_DATASET_CONTENT = re.compile(
    r"\b(how many|count|number of|distinct|average|mean|median|min|max|total|top|most|fewest|least|"
    r"earliest|latest|first|last|gap|gaps|speed|sog|distance|track|movement|history|position|positions|"
    r"within|radius|bounding|bbox|near|event|events|records?|represented|exist|available)\b|"
    r"كم|عدد|مميزة|مميز|أكثر|أقل|متوسط|أعلى|أدنى|أقدم|أحدث|أول|آخر|فجوة|فجوات|سرعة|"
    r"مسافة|مسار|حركة|موقع|مواقع|ضمن|نصف قطر|مربع|أحداث|سجل|سجلات|ممثلة|موجودة|متاحة",
    re.IGNORECASE,
)
_VESSEL_TOPIC = re.compile(
    r"\bvessel|\bship|\bais\b|\bmmsi\b|\bimo\b|سفين|السفن|المراكب", re.IGNORECASE
)

# --- Phase 3.1: deterministic structured routes ---------------------------------
# One grouped table of question families for the deterministic SSB layer. The
# pipeline's SSB pre-filter stays the outer gate; within compute() the branches
# run in this order, so the first matching family wins. No autonomous planner.
_DOC_INVENTORY_Q = re.compile(
    r"documentation (files?|documents?)|what documentation|schema and dictionary|"
    r"dictionary and schema|ملفات (ال)?توثيق|التوثيق المتاح|الوثائق المتاحة|مخطط قاعدة البيانات",
    re.IGNORECASE,
)
_REGISTRY_TOTAL_Q = re.compile(
    r"how many ssb (records|documents|files)|ssb records? (were )?ingested|"
    r"records? were ingested|documents? are available in (the )?ssb|"
    r"كم عدد سجلات SSB|كم عدد مستندات|عدد المستندات المتاحة",
    re.IGNORECASE,
)
_EVENT_KIND_COUNTS_Q = re.compile(
    r"events? of (each|every) (type|kind)|event counts? by|counts? by (type|kind|category)|"
    r"how many events of (each|every)|number of destination changes|"
    r"أحداث من كل نوع|عدد الأحداث حسب|إحصاء الأحداث|عدد تغييرات الوجهة",
    re.IGNORECASE,
)
_EVENTS_NEAR_Q = re.compile(
    r"events?.{0,50}(near|around|within)|(near|around|within).{0,50}events?|"
    r"أحداث.{0,40}(بالقرب|حول|ضمن)|بالقرب من هذا الموقع",
    re.IGNORECASE,
)
_LIVE_TIME_Q = re.compile(
    r"\b(today|yesterday|tonight|right now|currently|live feed|live data)\b|"
    r"أمس|اليوم|الآن|حاليا|حاليًا|بث مباشر|بيانات مباشرة",
    re.IGNORECASE,
)
_GAP_CAUSE_Q = re.compile(
    r"(cause|caused|why|reason).{0,50}\bgaps?\b|\bgaps?\b.{0,50}(cause|caused|why|reason)|"
    r"سبب.{0,40}فجوة|فجوة.{0,40}سبب|لماذا.{0,40}فجوة",
    re.IGNORECASE,
)
_VISIT_Q = re.compile(
    r"\bvisit(ed|s)?\b|\bports? (visited|called)\b|which locations|where (was|did).{0,30}observed|"
    r"زار|زيارة|الموانئ التي|المواقع التي",
    re.IGNORECASE,
)
_NUMERIC_ID_Q = re.compile(r"\b(mmsi|imo)\b\s*[:#]?\s*([0-9٠-٩۰-۹]{4,12})", re.IGNORECASE)
_SIGHTING_NAME_Q = re.compile(
    r"(ship )?sightings?.{0,50}(mention|name|identify|for|about|associated)|"
    r"(mention|name|identify).{0,50}(ship )?sightings?|"
    r"مشاهدات (ال)?سفن.{0,50}(تذكر|الاسم|مرتبطة)|"
    r"which sightings? (mention|name)",
    re.IGNORECASE,
)
_UPSTREAM_Q = re.compile(
    r"original (ssb )?(system|archive|source)|upstream|source system|"
    r"النظام الأصلي|المصدر الأصلي|الأرشيف الأصلي",
    re.IGNORECASE,
)
_DATASET_WORDS = (
    (r"\bnews\b|أخبار", "observations/news"),
    (r"\bais fixes?\b|\bfixes\b|نقاط AIS", "ais_fixes"),
    (r"\bconflict\b|صراع", "observations/conflict"),
    (r"\bstrikes?\b|ضربات", "observations/strike"),
    (r"\btaranis\b|تيرانيس", "observations/taranis"),
    (r"\btelegram\b|تليجرام", "observations/telegram"),
    (r"\bmaritime\b|بحري", "observations/maritime"),
    (r"\bdrone\b|مسيّرة", "observations/drone"),
    (r"\bflight\b|طائرات", "observations/flight"),
    (r"\bgnss\b|\bgps\b|تشويش", "observations/gps"),
    (r"\bthermal\b|حراري", "observations/thermal"),
)
_AMBIGUOUS_Q = re.compile(
    r"(ambiguous|غامض|مكرر).{0,30}(vessel|record|name|identit|سفينة|سجل|اسم|هوي)|"
    r"(vessel|record|name|identit|سفينة|سجل|اسم|هوي).{0,30}(ambiguous|غامض|مكرر)|"
    r"vessels? (with|sharing) the same name|duplicate vessel names|"
    r"أسماء مكررة|هويات غامضة|السجلات الغامضة",
    re.IGNORECASE,
)
_NAME_LOOKUP_Q = re.compile(
    r"\bvessel (called|named)\b|\bfind the vessel\b|\bwhich vessel\b|"
    r"السفينة المسماة|ابحث عن السفينة|أي سفينة|ما هي السفينة",
    re.IGNORECASE,
)
_COVERAGE_Q = re.compile(
    r"time range|time coverage|period covered|covered period|what range|"
    r"الفترة الزمنية|التغطية الزمنية|ما هي تغطية|ما النطاق الزمني",
    re.IGNORECASE,
)
_CATEGORY_Q = re.compile(
    r"(categories?|فئات|أنواع).{0,40}(observations?|الملاحظات)|"
    r"(observations?|الملاحظات).{0,40}(categories?|فئات|أنواع)",
    re.IGNORECASE,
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
    registry filtered by the user's roles (SSB administrators see every SSB
    document). Nothing here is hard-coded.
    """
    roles = ssb_role_ids(session, roles)
    rows = session.execute(
        select(Document.document_key, DocumentVersion.file_metadata, DocumentVersion.languages)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .where(
            Document.document_key.like("ssb:%"),
            DocumentVersion.is_latest.is_(True),
            # A subquery, not a join: a document shared with several of the
            # user's roles must still be counted once.
            Document.id.in_(
                select(DocumentRole.document_id).where(DocumentRole.role_id.in_(roles))
            ),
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


_EVENT_COUNT = re.compile(r"(vessel\s+events?|\bevents?\b|أحداث|حدث)", re.IGNORECASE)
_COUNT = re.compile(r"how many|count|number of|كم عدد|عدد", re.IGNORECASE)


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
        return S.resolve_vessel(vessels, western_digits(m.group(0)))
    m = re.search(r"\b\d{7}\b", question)
    if m:
        value = western_digits(m.group(0))
        if not imo_check_digit(value):
            # An IMO that fails its check digit is not an identity: keep it as
            # evidence for the caller's message, never resolve a vessel with it.
            return None, []
        return S.resolve_vessel(vessels, value)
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
        r"last\s+(\d{1,3})\s+days?|آخر\s+(\d{1,3})\s+يوم|خلال\s+(\d{1,3})\s+يوم",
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


def _localised_period(label: str, lang: str) -> str:
    """Translate the machine-generated period label into the answer language."""
    if lang != "ar":
        return label
    if label == "all available fixes":
        return "كل نقاط AIS المتاحة"
    m = re.fullmatch(r"last (\d{1,3}) days", label)
    if m:
        return f"آخر {m.group(1)} يومًا"
    m = re.fullmatch(r"month (\d{1,2})", label)
    if m:
        return f"الشهر {m.group(1)}"
    return label


def _doc_status(value: object) -> str:
    return str(getattr(value, "value", value))


def _documentation_inventory(
    session: Session,
    roles: list[int],
    lang: str,
    verify_points: Callable[[str], tuple[int, int]] | None = None,
) -> SsbResult | None:
    """The sample's documentation files: registry facts, then (if available) Qdrant.

    ``verify_points(version_id)`` returns ``(points, points_blocked_by_review_ok)``
    from the vector collection. Without it, searchability is explicitly
    *not independently verified* - registry eligibility is never presented as
    verified searchability.
    """
    rows = session.execute(
        select(
            DocumentVersion.file_name,
            Document.document_key,
            DocumentVersion.status,
            func.count(Chunk.id),
            DocumentVersion.id,
        )
        .join(Document, Document.id == DocumentVersion.document_id)
        .outerjoin(Chunk, Chunk.version_id == DocumentVersion.id)
        .where(
            Document.document_key.like("ssb:doc:%"),
            DocumentVersion.is_latest.is_(True),
            Document.deleted_at.is_(None),
            Document.id.in_(
                select(DocumentRole.document_id).where(DocumentRole.role_id.in_(roles))
            ),
        )
        .group_by(
            DocumentVersion.file_name,
            Document.document_key,
            DocumentVersion.status,
            DocumentVersion.id,
        )
        .order_by(Document.document_key)
    ).all()
    if not rows:
        return None
    ar = lang == "ar"
    lines = [
        (
            f"ملفات التوثيق في عينة SSB (سجل المستندات؛ لم يُفحص المحتوى هنا): {len(rows)}."
            if ar
            else "Documentation files in the SSB sample (document registry; "
            f"contents not inspected here): {len(rows)}."
        )
    ]
    for file_name, key, status, chunks, version_id in rows:
        state = _doc_status(status)
        eligible = state == "ready" and int(chunks) > 0
        label = str(key).removeprefix("ssb:doc:") or file_name
        if not eligible:
            verdict = "NOT SEARCHABLE (registry: needs_review or no chunks)"
        elif verify_points is None:
            verdict = "ELIGIBLE ACCORDING TO REGISTRY; SEARCHABILITY NOT VERIFIED"
        else:
            points, blocked = verify_points(str(version_id))
            if points == 0:
                verdict = "NOT SEARCHABLE (no points in the vector index)"
            elif blocked >= points:
                verdict = f"NOT SEARCHABLE ({blocked} of {points} points blocked by review_ok)"
            elif blocked:
                verdict = f"PARTIALLY SEARCHABLE ({blocked} of {points} points blocked)"
            else:
                verdict = f"VERIFIED SEARCHABLE ({points} points)"
        lines.append(
            f"- {label}: REGISTERED, INGESTED, HAS CHUNKS {int(chunks)}, status {state} -> {verdict}"
        )
    lines.append(
        "المصدر: سجل المستندات (documents/document_versions)"
        + ("؛ وتحقق Qdrant لحالة review_ok." if verify_points is not None else "؛ لم يُتحقق من Qdrant.")
        if ar
        else "Source: document registry (documents/document_versions)"
        + (
            "; Qdrant review_ok verified."
            if verify_points is not None
            else "; Qdrant searchability NOT independently verified."
        )
    )
    return SsbResult(
        "\n".join(lines),
        "SELECT d.document_key, dv.file_name, dv.status, count(c.id) FROM documents d "
        "JOIN document_versions dv ON dv.document_id=d.id LEFT JOIN chunks c ON c.version_id=dv.id "
        "WHERE d.document_key LIKE 'ssb:doc:%' GROUP BY 1,2,3",
        "document registry",
        "",
        "",
        "",
    )


def _upstream_answer(
    session: Session, roles: list[int], lang: str, question: str
) -> SsbResult | None:
    """Local sample vs upstream source: what is known, and what is not."""
    target = next(
        (ds for pat, ds in _DATASET_WORDS if re.search(pat, question, re.IGNORECASE)), None
    )
    if target is None:
        return None
    entries = dataset_inventory(session, roles)
    entry = next((e for e in entries if e.get("dataset_id") == target), None)
    ar = lang == "ar"
    if entry is None:
        text = (
            f"{target}: ليس في كتالوج البيانات المحلي - الإجمالي الأصلي غير معروف."
            if ar
            else f"{target}: not in the local dataset catalogue - the upstream total is unknown."
        )
        return SsbResult(
            text,
            "SELECT * FROM dataset_catalog WHERE dataset_id = :id",
            "dataset_catalog.json",
            "",
            "",
            "",
            NO_MATCH,
        )
    available = entry.get("available_count")
    upstream = entry.get("source_total")
    ingested = entry.get("ingested_count")
    if ar:
        lines = [
            f"{target} (من الكتالوج المحلي وسجل المستندات):",
            f"- المتاح في العينة المحلية: {available}",
            f"- الإجمالي الأصلي في الكتالوج: {upstream if upstream is not None else 'غير معروف (غير مذكور)'}",
            f"- المستندات المُدخلة: {ingested}",
        ]
        lines.append(
            "الإجمالي الأصلي غير مذكور في الكتالوج، ولا يُقدَّر."
            if upstream is None
            else "رقم النظام الأصلي مأخوذ من الكتالوج ولم يُتحقق منه مباشرة أمام النظام الأصلي."
        )
        lines.append(
            "العينة المحلية ليست النظام الأصلي: لا يُقدَّم عدد من العينة على أنه إجمالي النظام الأصلي."
        )
    else:
        lines = [
            f"{target} (from the local catalogue and registry):",
            f"- available in the local sample: {available}",
            f"- upstream total in the catalogue: {upstream if upstream is not None else 'unknown (not stated)'}",
            f"- ingested documents: {ingested}",
        ]
        lines.append(
            "The upstream total is not stated in the catalogue and is not estimated."
            if upstream is None
            else "The upstream figure is catalogue metadata; it was not independently verified "
            "against the upstream system."
        )
        lines.append(
            "The local sample is not the upstream system: a count from the sample is never "
            "reported as the upstream total."
        )
    return SsbResult(
        "\n".join(lines),
        "SELECT dataset_id, available_count, source_total, ingested_count "
        "FROM dataset_catalog JOIN registry",
        "dataset_catalog.json",
        "",
        "",
        "",
        NOT_INGESTED,
    )


def _ambiguous_inventory(
    session: Session, roles: list[int], lang: str, storage: LocalStorage
) -> SsbResult | None:
    """Every vessel name attached to more than one identity, with its candidates."""
    from app.ssb import inventory as INV

    inv = INV.build_inventory(session, roles, storage)
    ambiguous = {n: sorted(v) for n, v in inv.name_index.items() if len(v) > 1}
    ar = lang == "ar"
    meta = inv.source_meta.get("tracked-vessels") or next(iter(inv.source_meta.values()), {})
    if not inv.identities:
        text = (
            "لا توجد سجلات SSB منظمة متاحة لهذا الدور."
            if ar
            else "No SSB structured records are accessible with this role."
        )
        return SsbResult(
            text,
            "identity inventory: no permitted records",
            meta.get("file_name", ""),
            meta.get("version_id", ""),
            meta.get("document_id", ""),
            meta.get("sheet") or "",
            NOT_PERMITTED,
        )
    lines = [
        (
            f"أسماء السفن المرتبطة بأكثر من هوية: {len(ambiguous)}. الاسم وحده لا يحدد سفينة واحدة."
            if ar
            else f"Vessel names attached to more than one identity: {len(ambiguous)}. "
            "A name alone cannot identify a unique vessel."
        )
    ]
    for name in sorted(ambiguous):
        ids = ambiguous[name]
        details = []
        for iid in ids:
            ident = inv.identities[iid]
            details.append(
                f"{iid} [{_ident_label(ident, lang)}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: "
                f"{', '.join(sorted(ident.datasets)) or '-'}]"
            )
        lines.append(
            f"- {name}: {len(ids)} {'مرشحًا' if ar else 'candidates'}: " + "; ".join(details)
        )
    return SsbResult(
        "\n".join(lines),
        "name index over the SSB inventory (all candidates, none selected)",
        meta.get("file_name", ""),
        meta.get("version_id", ""),
        meta.get("document_id", ""),
        meta.get("sheet") or "",
        CONFLICTING_IDENTITY,
    )


def _ident_label(ident: Any, lang: str) -> str:
    parts = []
    if ident.mmsi:
        parts.append("MMSI " + ", ".join(sorted(ident.mmsi)))
    if ident.imo:
        parts.append("IMO " + ", ".join(sorted(ident.imo)))
    return ", ".join(parts) or ("غير محدد" if lang == "ar" else "no identifier")


def _named_vessel_lookup(
    question: str, lang: str, session: Session, roles: list[int], storage: LocalStorage
) -> SsbResult | None:
    """Identity lookup by an explicitly named vessel: confirm, or clarify, never guess."""
    m = re.search(
        r"(?:called|named)\s+(.+?)(?:[?.،]|$)|المسماة\s+(.+?)(?:[?.،]|$)", question, re.IGNORECASE
    )
    if not m:
        return None
    raw = (m.group(1) or m.group(2) or "").strip()
    if not raw:
        return None
    from app.ssb import inventory as INV

    inv = INV.build_inventory(session, roles, storage)
    if not inv.identities:
        return None
    found = INV.identity_for_value(inv, raw)
    if not found:
        return None
    ar = lang == "ar"
    meta = inv.source_meta.get("tracked-vessels") or next(iter(inv.source_meta.values()), {})
    if len(found) > 1:
        lines = [
            (
                f'اسم غامض - ليس هوية: {len(found)} سفينة تطابق "{raw}". حدد واحدة بـ MMSI أو IMO.'
                if ar
                else f'AMBIGUOUS NAME - NOT IDENTITY: {len(found)} vessels match "{raw}". '
                "Say which one by MMSI or IMO."
            )
        ]
        lines += [
            f"- {i.inventory_id}: {_ident_label(i, lang)}; "
            f"{'الأسماء' if ar else 'names'}: {', '.join(i.names) or '-'}"
            for i in found[:6]
        ]
        return SsbResult(
            "\n".join(lines),
            "name index over the SSB inventory (candidates listed, never merged)",
            meta.get("file_name", ""),
            meta.get("version_id", ""),
            meta.get("document_id", ""),
            meta.get("sheet") or "",
        )
    ident = found[0]
    text = (
        f"رابط مؤكد بالمعرّف: {raw} -> {ident.inventory_id}: {_ident_label(ident, lang)}; "
        f"مجموعات البيانات: {', '.join(sorted(ident.datasets))}."
        if ar
        else f"CONFIRMED IDENTIFIER LINK: {raw} -> {ident.inventory_id}: "
        f"{_ident_label(ident, lang)}; datasets: {', '.join(sorted(ident.datasets))}."
    )
    return SsbResult(
        text,
        "identity component by valid MMSI/IMO from the SSB inventory",
        meta.get("file_name", ""),
        meta.get("version_id", ""),
        meta.get("document_id", ""),
        meta.get("sheet") or "",
    )


def _registry_total(session: Session, roles: list[int], lang: str) -> SsbResult | None:
    """Document/version counts from the registry - never presented as source records."""
    allowed = select(DocumentRole.document_id).where(DocumentRole.role_id.in_(roles))
    docs = (
        session.scalar(
            select(func.count())
            .select_from(Document)
            .where(
                Document.document_key.like("ssb:%"),
                Document.deleted_at.is_(None),
                Document.id.in_(allowed),
            )
        )
        or 0
    )
    if not docs:
        return None
    versions = (
        session.scalar(
            select(func.count())
            .select_from(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Document.document_key.like("ssb:%"),
                Document.deleted_at.is_(None),
                Document.id.in_(allowed),
            )
        )
        or 0
    )
    ar = lang == "ar"
    lines = [
        (
            f"مستندات SSB في السجل (المتاحة لك): {docs}؛ إصدارات المستندات: {versions}."
            if ar
            else f"SSB documents in the registry (visible to you): {docs}; "
            f"document versions: {versions}."
        ),
        (
            "هذا عدد مستندات وليس عدد سجلات مصدرية. أعداد السجلات لكل مجموعة بيانات في جرد "
            "البيانات؛ إجماليات النظام الأصلي معروفة لبعض المجموعات فقط ولا تُقدَّر."
            if ar
            else "This is a document count, not a source-record count. Per-dataset source "
            "records are in the dataset inventory; upstream totals are known only for some "
            "datasets and are never estimated."
        ),
    ]
    return SsbResult(
        "\n".join(lines),
        "SELECT count(*) FROM documents WHERE document_key LIKE 'ssb:%'",
        "document registry",
        "",
        "",
        "",
    )


def _category_counts_answer(entries: list[dict[str, Any]], lang: str) -> SsbResult:
    """Dataset families ranked by ingested records - not event types or vessel types."""
    ingested = sorted(
        (e for e in entries if (e.get("ingested_count") or 0) > 0),
        key=lambda e: (-(e.get("ingested_count") or 0), str(e.get("dataset_id"))),
    )
    ar = lang == "ar"
    lines = [
        (
            "مجموعات البيانات المُدخلة مرتبة حسب عدد السجلات المُدخلة "
            "(وليست أنواع الأحداث أو أنواع السفن):"
            if ar
            else "Ingested dataset families ranked by ingested record count "
            "(not event types or vessel types):"
        )
    ]
    for e in ingested[:15]:
        lines.append(
            f"- {e.get('dataset_id')}: {e.get('ingested_count')} ingested of "
            f"{e.get('available_count')} available in the sample"
        )
    lines.append(

            "المصدر: جرد البيانات (الكتالوج + سجل المستندات). الأعداد عينة وليست "
            "إجماليات النظام الأصلي إلا حيث يُذكر."
            if ar
            else "Source: dataset inventory (catalogue + document registry). Counts are "
            "sample counts, not upstream totals unless stated."

    )
    return SsbResult("\n".join(lines), "inventory counts grouped by dataset family", "dataset_catalog.json", "", "", "")


#: Authoritative timestamp fields per structured dataset, and what each means.
#: Source-event time and ingestion/delivery time are never interchangeable.
COVERAGE_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    "fixes": (("at", "source position time"),),
    "tracked-vessels": (
        ("position_at", "reported position time"),
        ("last_seen_at", "last seen / ingestion time"),
    ),
    "vessel-events": (("occurred_at", "event occurrence time"), ("sent_at", "delivery time")),
    "ship-sightings": (
        ("posted_at", "source post time"),
        ("seen_at", "sighting time"),
        ("collected_at", "collection time"),
    ),
    "ais-contacts": (("first_seen_at", "first seen"), ("updated_at", "last update")),
    "area-contacts": (
        ("first_observed_at", "first observation"),
        ("last_observed_at", "last observation"),
    ),
    "screening-state": (("first_seen", "first seen"), ("last_sent_at", "last sent")),
    "map-events": (("occurred_at", "event occurrence time"), ("recorded_at", "record time")),
}
_COVERAGE_HINTS = (
    (r"\bgnss\b|\bgps\b|تشويش|انتحال", "gnss"),
    (r"\bevents?\b|أحداث|حدث", "vessel-events"),
    (r"\bsightings?\b|مشاهدات", "ship-sightings"),
    (r"\bscreening\b|فحص", "screening-state"),
    (r"\bmap[- ]events?\b|أحداث الخريطة", "map-events"),
    (r"\bcontacts?\b|جهات اتصال", "ais-contacts"),
    (r"\btracked[- ]vessels?\b|السفن المتتبعة", "tracked-vessels"),
    (r"\bais fixes?\b|\bfixes\b|نقاط AIS", "fixes"),
)


def _coverage_dataset(question: str) -> str:
    """The dataset a coverage question is about (AIS fixes when none is named)."""
    for pattern, dataset in _COVERAGE_HINTS:
        if re.search(pattern, question, re.IGNORECASE):
            return dataset
    return "fixes"


def _coverage_ranges(
    rows: list[dict[str, Any]], fields: tuple[tuple[str, str], ...]
) -> dict[str, dict[str, Any]]:
    """Per timestamp field: meaning, count of non-null values, min and max.

    A malformed timestamp is skipped and counted (``invalid``) instead of
    aborting the whole coverage answer: one bad row must not hide the range of
    the remaining records.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, meaning in fields:
        values: list[datetime] = []
        invalid = 0
        for r in rows:
            try:
                parsed = S.parse_time(r.get(name))
            except ValueError:
                invalid += 1
                continue
            if parsed is not None:
                values.append(parsed)
        out[name] = {
            "meaning": meaning,
            "count": len(values),
            "min": min(values) if values else None,
            "max": max(values) if values else None,
            "invalid": invalid,
        }
    return out


def _dataset_coverage(
    session: Session,
    roles: list[int],
    storage: LocalStorage,
    dataset: str,
    fixes_all: list[S.Fix] | None = None,
    fixes_meta: dict[str, Any] | None = None,
) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, Any]]:
    """Coverage lines, per-field ranges and source metadata for one dataset."""
    from app.ssb import inventory as INV

    fields = COVERAGE_FIELDS.get(dataset, ())
    if dataset == "fixes" and fixes_all is not None:
        rows = [{"at": f.at.isoformat()} for f in fixes_all]
        meta = fixes_meta or {}
    else:
        sources = [
            src for src in INV.load_source_rows(session, roles, storage) if src["dataset"] == dataset
        ]
        rows = [src["row"] for src in sources]
        meta = (
            {
                "file_name": sources[0]["file_name"],
                "version_id": sources[0]["version_id"],
                "document_id": sources[0]["document_id"],
                "sheet": sources[0]["sheet"],
            }
            if sources
            else {}
        )
    if not rows:
        return [f"{dataset}: coverage not verified (no ingested records)."], {}, meta
    ranges = _coverage_ranges(rows, fields)
    lines = [f"{dataset} coverage ({len(rows)} records):"]
    for name, r in ranges.items():
        if r["count"]:
            lines.append(
                f"- {name} ({r['meaning']}): {_fmt(r['min'])} to {_fmt(r['max'])} "
                f"[{r['count']} values, UTC]"
            )
            if r.get("invalid"):
                lines.append(
                    f"  ({r['invalid']} malformed value(s) skipped, not counted in the range)"
                )
        else:
            lines.append(f"- {name} ({r['meaning']}): no values - not verified")
    return lines, ranges, meta


def _requested_date_outside(question: str, ranges: dict[str, dict[str, Any]]) -> bool:
    """True when an explicit date in the question falls outside the primary range."""
    m = re.search(r"\b(20\d{2})-(\d{2})(?:-(\d{2}))?\b", question)
    primary = next((r for r in ranges.values() if r["min"] and r["max"]), None)
    if not m or primary is None:
        return False
    try:
        asked = datetime(
            int(m.group(1)), int(m.group(2)), int(m.group(3) or 1), tzinfo=UTC
        )
    except ValueError:
        return False
    return asked < primary["min"].replace(day=1, hour=0, minute=0) or asked > primary["max"]


def _coverage_answer(
    question: str,
    lang: str,
    dataset: str,
    coverage: list[str],
    meta: dict[str, Any],
    live: bool,
    ingested: bool = True,
    range_request: bool = False,
) -> SsbResult:
    ar = lang == "ar"
    ais = dataset == "fixes"
    if range_request and ingested:
        # A plain "what time range does X cover" question is an answer, not an abstention.
        head = (
            f"التغطية الزمنية الموثقة لـ {dataset} (UTC):"
            if ar
            else f"Verified temporal coverage for {dataset} (UTC):"
        )
        tail = (
            "النطاق أعلاه يخص مجموعة البيانات المذكورة فقط."
            if ar
            else "The range above belongs to the named dataset only."
        )
        return SsbResult(
            "\n".join([head, *coverage, tail]),
            "SELECT min(ts), max(ts) FROM <dataset> -- per authoritative timestamp field",
            meta.get("file_name", ""),
            meta.get("version_id", ""),
            meta.get("document_id", ""),
            meta.get("sheet") or "",
        )
    if not ingested:
        head = (
            f"{dataset} غير مُدخلة: لا يمكن إثبات تغطيتها الزمنية."
            if ar
            else f"{dataset} is not ingested: its temporal coverage cannot be established."
        )
        tail = (
            "التغطية أعلاه خاصة بمجموعة البيانات المذكورة فقط."
            if ar
            else "The range above belongs to the named dataset only."
        )
        return SsbResult(
            "\n".join([head, *coverage, tail]),
            "coverage: dataset not ingested",
            meta.get("file_name", ""),
            meta.get("version_id", ""),
            meta.get("document_id", ""),
            meta.get("sheet") or "",
            NOT_INGESTED,
        )
    if ar:
        head = (
            (
                "عينة SSB تحتوي بيانات AIS تاريخية وليست بثًا مباشرًا."
                if ais
                else f"عينة SSB تحتوي بيانات تاريخية وليست بثًا مباشرًا ({dataset})."
            )
            if live
            else f"الفترة المطلوبة خارج التغطية الموثقة ({dataset})."
        )
    else:
        head = (
            (
                "The SSB sample contains historical AIS data, not a live feed: the "
                "requested period is outside its coverage."
                if ais
                else f"The SSB sample contains historical data, not a live feed ({dataset}): "
                "the requested period is outside its coverage."
            )
            if live
            else f"The requested period is outside the verified coverage ({dataset})."
        )
    tail = (
        "اطلب تاريخًا ضمن النطاق أعلاه."
        if ar
        else "Ask for a date within the range above."
    )
    return SsbResult(
        "\n".join([head, *coverage, tail]),
        "SELECT min(ts), max(ts) FROM <dataset> -- per authoritative timestamp field",
        meta.get("file_name", ""),
        meta.get("version_id", ""),
        meta.get("document_id", ""),
        meta.get("sheet") or "",
        OUT_OF_COVERAGE,
    )


def _event_kind_counts(rows: list[dict[str, Any]], lang: str, ev: dict[str, Any]) -> SsbResult:
    counts = Counter(str(e.get("kind")) for e in rows)
    ar = lang == "ar"
    lines = [
        "عدد أحداث السفن حسب النوع (الجدول المُدخل):"
        if ar
        else "Vessel-event counts by kind (ingested table):"
    ]
    lines += [f"- {k}: {n}" for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    lines.append(
        "هذا عدد العينة المُدخلة وليس النظام الأصلي."
        if ar
        else "This counts the ingested sample, not the upstream system."
    )
    return SsbResult(
        "\n".join(lines),
        "SELECT kind, count(*) FROM vessel_events GROUP BY kind",
        ev["file_name"],
        ev["version_id"],
        ev["document_id"],
        ev["sheet"] or "",
    )


def _events_near(
    question: str,
    lang: str,
    ev_rows: list[dict[str, Any]],
    fixes: list[S.Fix],
    vessels: list[S.Vessel],
    ev: dict[str, Any],
) -> SsbResult:
    """Events within a radius of coordinates or of a vessel's last recorded position."""
    ar = lang == "ar"
    pts = _coords(question)
    center: tuple[float, float] | None = pts[0] if pts else None
    reference = ""
    if center is None:
        vessel, _ = _find_vessel(question, vessels)
        if vessel is not None:
            own = [
                f
                for f in fixes
                if f.vessel_key == vessel.key or (vessel.mmsi and f.mmsi == vessel.mmsi)
            ]
            if own:
                last = S.ordered(own)[-1]
                center = (last.lat, last.lon)
                ident = f", MMSI {vessel.mmsi}" if vessel.mmsi else ""
                reference = (
                    f"آخر موقع مسجل لـ {vessel.name}{ident} في {_fmt(last.at)}"
                    if ar
                    else f"last recorded position of {vessel.name}{ident} at {_fmt(last.at)}"
                )
    if center is None:
        msg = (
            "حدد مرجعًا جغرافيًا: إحداثيات أو سفينة لها مواقع مسجلة، ونصف قطر "
            '(مثل "داخل 50 كم من 27.5, 33.0").'
            if ar
            else "Give a geographic reference: coordinates or a vessel with recorded "
            'positions, and a radius (e.g. "within 50 km of 27.5, 33.0").'
        )
        return SsbResult(
            msg,
            "events near: missing geographic reference",
            ev["file_name"],
            ev["version_id"],
            ev["document_id"],
            ev["sheet"] or "",
        )
    m = _RADIUS.search(question)
    radius = float(_AR_NUM.get(m.group("n"), m.group("n"))) if m else 50.0
    selected: list[tuple[float, dict[str, Any]]] = []
    for e in ev_rows:
        try:
            lat, lon = float(e.get("lat")), float(e.get("lon"))
        except (TypeError, ValueError):
            continue
        km = S.haversine_km(center[0], center[1], lat, lon)
        if km <= radius:
            selected.append((km, e))
    selected.sort(key=lambda p: p[0])
    head = (
        f"أحداث ضمن {radius:g} كم من {center[0]}, {center[1]}"
        + (f" (المرجع: {reference})" if reference else "")
        + f": {len(selected)}."
        if ar
        else f"Events within {radius:g} km of {center[0]}, {center[1]}"
        + (f" (reference: {reference})" if reference else "")
        + f": {len(selected)}."
    )
    lines = [head]
    if m is None:
        lines.append("لم يُذكر نصف قطر: استُخدم 50 كم." if ar else "No radius was given: 50 km was used.")
    for km, e in selected[:10]:
        at = _fmt(S.parse_time(e.get("occurred_at")))
        lines.append(
            f"- {e.get('kind')} في {at} ({km:.1f} كم) [{e.get('id')}]"
            if ar
            else f"- {e.get('kind')} at {at} ({km:.1f} km) [{e.get('id')}]"
        )
    lines.append(
        "المواقع كما هي مخزنة؛ لا يُستنتج منها حد بحري رسمي."
        if ar
        else "Positions are as stored; no official maritime boundary is inferred."
    )
    return SsbResult(
        "\n".join(lines),
        "SELECT * FROM vessel_events WHERE haversine(lat, lon, center) <= radius",
        ev["file_name"],
        ev["version_id"],
        ev["document_id"],
        ev["sheet"] or "",
    )


def _gap_cause_answer(
    vessel: S.Vessel, fixes: list[S.Fix], lang: str, fx: dict[str, Any]
) -> SsbResult:
    gaps = S.detect_gaps(fixes, 360)
    ar = lang == "ar"
    lines = [
        "السبب: غير مسجل في بيانات AIS المتاحة."
        if ar
        else "Cause: not recorded in the available AIS data."
    ]
    if gaps:
        lines.append(
            f"فجوات تتجاوز 6 ساعات: {len(gaps)}"
            if ar
            else f"Gaps over 6 h: {len(gaps)}"
        )
        for g in gaps[:5]:
            lines.append(
                f"  - {_fmt(g['before'].at)} -> {_fmt(g['after'].at)}: {g['minutes'] / 60:.1f} h"
            )
    lines.append("نقص بيانات AIS ليس دليلًا على نية." if ar else "Missing AIS data is not evidence of intent.")
    return SsbResult(
        "\n".join(lines),
        f"SELECT gap windows FROM fixes WHERE vessel_key = '{vessel.key}' ORDER BY at",
        fx["file_name"],
        fx["version_id"],
        fx["document_id"],
        fx["sheet"] or "",
        CAUSE_NOT_RECORDED,
    )


def _visits_answer(
    vessel: S.Vessel,
    fixes: list[S.Fix],
    ev_rows: list[dict[str, Any]],
    lang: str,
    fx: dict[str, Any],
) -> SsbResult:
    """Recorded destination changes vs inferred stay areas vs raw positions."""
    ar = lang == "ar"
    dests: list[tuple[str, str]] = []
    for e in ev_rows:
        if str(e.get("vessel_key")) != vessel.key or e.get("kind") != "dest_changed":
            continue
        meta = json.loads(e["meta"]) if e.get("meta") else {}
        dests.append((str(e.get("occurred_at")), str(meta.get("destination") or "?")))
    dests.sort()
    stays = S.visited_locations(S.ordered(fixes), 1.0)
    lines = [
        f"تغييرات الوجهة المسجلة (أحداث): {len(dests)}"
        if ar
        else f"Recorded destination changes (events): {len(dests)}"
    ]
    lines += [f"  - {at}: {dest}" for at, dest in dests[:10]]
    lines.append(
        "مناطق البقاء المحسوبة من المواقع (تجميع 1 كم؛ زيارات مُستنتجة وليست موانئ مؤكدة): "
        f"{len(stays)}"
        if ar
        else "Stay areas computed from positions (1 km clustering; inferred visits, not "
        f"confirmed port calls): {len(stays)}"
    )
    lines += [
        f"  - {v['lat']:.5f}, {v['lon']:.5f} ({_fmt(v['first_at'])} -> {_fmt(v['last_at'])})"
        for v in stays[:8]
    ]
    lines.append(
        f"ملاحظات المواقع: {len(fixes)} نقطة AIS."
        if ar
        else f"Position observations: {len(fixes)} AIS fixes."
    )
    lines.append(
        "لا تُسند أسماء موانئ: لا توجد سجلات زيارة موانئ في البيانات."
        if ar
        else "No port names are assigned: the data has no port-visit records."
    )
    return SsbResult(
        "\n".join(lines),
        f"SELECT * FROM fixes WHERE vessel_key = '{vessel.key}' ORDER BY at",
        fx["file_name"],
        fx["version_id"],
        fx["document_id"],
        fx["sheet"] or "",
    )


def _proximity_params(question: str) -> dict[str, Any]:
    """Requested distance / time difference / window, bounded by the settings."""
    s = get_settings()
    out: dict[str, Any] = {
        "radius_km": s.ssb_proximity_radius_km,
        "delta_minutes": s.ssb_proximity_delta_minutes,
        "window_hours": s.ssb_proximity_window_hours,
        "max_window_hours": s.ssb_proximity_max_window_hours,
        "max_results": s.ssb_proximity_max_results,
        "max_candidates": s.ssb_proximity_max_candidates,
        "explicit_radius": False,
        "explicit_delta": False,
        "explicit_window": False,
        "clamped": False,
    }
    m = _RADIUS.search(question)
    if m:
        out["radius_km"] = float(_AR_NUM.get(m.group("n"), m.group("n")))
        out["explicit_radius"] = True
    else:
        # "… and 50 km" without a radius keyword still states a distance.
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:km|kilomet(?:er|re)s?|كم|كيلومتر)", question, re.I)
        if m:
            out["radius_km"] = float(_AR_NUM.get(m.group(1), m.group(1)))
            out["explicit_radius"] = True
    m = re.search(r"within\s+(\d+(?:\.\d+)?)\s*(?:min|minutes)|خلال\s+(\d+)\s*دقيقة", question, re.I)
    if m:
        out["delta_minutes"] = float(m.group(1) or m.group(2))
        out["explicit_delta"] = True
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|ساعة)|last\s+(\d+)\s*hours?", question, re.I)
    if m:
        out["window_hours"] = float(m.group(1) or m.group(2))
        out["explicit_window"] = True
    if out["window_hours"] > out["max_window_hours"]:
        out["window_hours"] = out["max_window_hours"]
        out["clamped"] = True
    return out


def _all_vessel_proximity(
    fixes: list[S.Fix],
    vessels: list[S.Vessel],
    start: datetime,
    end: datetime,
    *,
    delta_minutes: float,
    radius_km: float,
    max_results: int,
    max_candidates: int,
    focus_key: str | None = None,
) -> dict[str, Any]:
    """Bounded near-pair discovery over AIS fixes (time window + spatial grid).

    For each fix, a deque holds exactly the fixes inside [at, at + delta]; a
    spatial grid over those fixes yields only neighbours within the radius, and
    every unordered pair is distance-checked once. One deterministic record per
    vessel pair (closest, then earliest). Invalid coordinates/timestamps are
    skipped. ``candidates`` is the number of exact distance checks (fix pairs of
    different vessels inside the time window whose grid cells are within the
    radius); ``max_candidates`` bounds that work and sets ``truncated``.
    """
    names = {
        v.mmsi: v.name
        for v in vessels
        if v.mmsi and normalize_mmsi(v.mmsi) and normalize_mmsi(v.mmsi).valid
    }
    pool = sorted(
        (
            f
            for f in fixes
            if f.at is not None
            and start <= f.at < end
            and -90 <= f.lat <= 90
            and -180 <= f.lon <= 180
        ),
        key=lambda f: (f.at, f.vessel_key),
    )
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    candidates = 0
    truncated = False
    if not pool:
        return {"pool": 0, "candidates": 0, "pairs": 0, "shown": [], "truncated": False, "max_results": max_results}
    # Degrees per grid cell: the cell is never smaller than the radius at any
    # latitude of the pool, so one ring of neighbouring cells is sufficient.
    max_abs_lat = min(89.0, max(abs(f.lat) for f in pool))
    lat_step = radius_km / 111.0
    lon_step = radius_km / (111.0 * max(0.02, math.cos(math.radians(max_abs_lat))))
    # Longitudes are mapped to [0, 360) and longitude cells wrap around, so a
    # near pair on either side of the antimeridian (or of 0°) shares a cell or
    # sits in adjacent cells.
    lon_cells = max(1, math.ceil(360.0 / lon_step))

    def cell(f: S.Fix) -> tuple[int, int]:
        return (
            int(math.floor(f.lat / lat_step)),
            int(math.floor((f.lon % 360.0) / lon_step)) % lon_cells,
        )

    cells: dict[tuple[int, int], list[S.Fix]] = defaultdict(list)
    window: deque[S.Fix] = deque()
    j = 0
    delta_s = delta_minutes * 60
    for a in pool:
        while j < len(pool) and (pool[j].at - a.at).total_seconds() <= delta_s:
            b = pool[j]
            window.append(b)
            cells[cell(b)].append(b)
            j += 1
        while window and window[0].at < a.at:
            old = window.popleft()
            bucket = cells[cell(old)]
            bucket.remove(old)
            if not bucket:
                del cells[cell(old)]
        ca, cb = cell(a)
        wanted = {
            (ca + dlat, (cb + dlon) % lon_cells)
            for dlat in (-1, 0, 1)
            for dlon in (-1, 0, 1)
        }
        neighbours = sorted(
            (c for c in cells if c in wanted),
            key=lambda c: (abs(c[0] - ca) + min(abs(c[1] - cb), lon_cells - abs(c[1] - cb)), c),
        )
        for c in neighbours:
            for b in sorted(cells[c], key=lambda f: (f.at, f.vessel_key)):
                if b is a or b.vessel_key == a.vessel_key:
                    continue
                # each unordered pair once
                if b.at < a.at or (b.at == a.at and b.vessel_key < a.vessel_key):
                    continue
                candidates += 1
                if candidates > max_candidates:
                    truncated = True
                    break
                if focus_key and focus_key not in (a.vessel_key, b.vessel_key):
                    continue
                km = S.haversine_km(a.lat, a.lon, b.lat, b.lon)
                if km > radius_km:
                    continue
                key = tuple(sorted((a.vessel_key, b.vessel_key)))
                minutes = round(abs((b.at - a.at).total_seconds()) / 60, 1)
                rank = (round(km, 3), minutes)
                old = pairs.get(key)
                if old is None or rank < (old["km"], old["minutes"]):
                    pairs[key] = {
                        "a": a.vessel_key,
                        "b": b.vessel_key,
                        "a_mmsi": a.mmsi,
                        "b_mmsi": b.mmsi,
                        "a_name": names.get(a.mmsi),
                        "b_name": names.get(b.mmsi),
                        "at_a": a.at,
                        "at_b": b.at,
                        "km": round(km, 3),
                        "minutes": minutes,
                    }
            if truncated:
                break
        if truncated:
            break
    ordered = sorted(pairs.values(), key=lambda p: (p["minutes"], p["km"], p["a"], p["b"]))
    return {
        "pool": len(pool),
        "candidates": candidates,
        "pairs": len(ordered),
        "shown": ordered[:max_results],
        "truncated": truncated,
        "max_results": max_results,
    }


def _all_vessel_proximity_answer(
    question: str,
    lang: str,
    fixes: list[S.Fix],
    vessels: list[S.Vessel],
    fx: dict[str, Any],
    focus: S.Vessel | None = None,
) -> SsbResult:
    """Answer "which vessels were near each other" with a bounded, labelled search."""
    ar = lang == "ar"
    params = _proximity_params(question)
    if fixes:
        end = max(f.at for f in fixes) + timedelta(seconds=1)
        start = end - timedelta(hours=params["window_hours"])
    else:
        return SsbResult(
            "لا توجد نقاط AIS متاحة." if ar else "No AIS fixes are available.",
            "proximity: no fixes",
            fx["file_name"],
            fx["version_id"],
            fx["document_id"],
            fx["sheet"] or "",
            NO_MATCH,
        )
    result = _all_vessel_proximity(
        fixes,
        vessels,
        start,
        end,
        delta_minutes=params["delta_minutes"],
        radius_km=params["radius_km"],
        max_results=params["max_results"],
        max_candidates=params["max_candidates"],
        focus_key=focus.key if focus is not None else None,
    )
    lines = [
        "ارتباط محتمل — غير مؤكد" if ar else "POSSIBLE ASSOCIATION — NOT CONFIRMED",
        (
            f"البحث: fixes.csv، من {_fmt(start)} إلى {_fmt(end)} "
            f"(آخر {params['window_hours']:g} ساعة)، خلال {params['delta_minutes']:g} دقيقة "
            f"وداخل {params['radius_km']:g} كم."
            if ar
            else f"Search: fixes.csv, {_fmt(start)} to {_fmt(end)} "
            f"(last {params['window_hours']:g} h), within {params['delta_minutes']:g} min and "
            f"{params['radius_km']:g} km."
        )
        + (
            (f" السفينة المرجعية: {focus.name}." if ar else f" Focus vessel: {focus.name}.")
            if focus is not None
            else ""
        ),
        (
            f"أزواج مرشحة: {result['candidates']}؛ أزواج مطابقة: {result['pairs']} "
            f"(يُعرض {len(result['shown'])} كحد أقصى {params['max_results']})."
            if ar
            else f"Candidate pairs: {result['candidates']}; matching pairs: {result['pairs']} "
            f"(showing up to {params['max_results']})."
        ),
    ]
    if params["clamped"]:
        lines.append(
            "طُلب نطاق زمني أطول من الحد، فتم قصره إلى الحد الأقصى."
            if ar
            else "The requested window exceeded the maximum and was clamped."
        )
    if result["truncated"]:
        lines.append(
            "تم بلوغ حد الأزواج المرشحة؛ النتائج جزئية."
            if ar
            else "The candidate cap was reached; the results are partial."
        )
    if not result["pairs"]:
        lines.append(
            "لا توجد أزواج سفن داخل النافذة الزمنية والمسافة المحددتين."
            if ar
            else "No vessel pairs were found within the time window and distance."
        )
    for p in result["shown"]:
        a = f"{p['a_name'] or p['a']} ({p['a_mmsi'] or p['a']})"
        b = f"{p['b_name'] or p['b']} ({p['b_mmsi'] or p['b']})"
        lines.append(
            f"- {a} / {b}: {_fmt(p['at_a'])} / {_fmt(p['at_b'])} "
            f"({p['minutes']:g} min, {p['km']:g} km)"
        )
    lines.append(
        "ملاحظة: القرب الزماني والمكاني ارتباط محتمل فقط، وليس دليلًا على لقاء أو تواصل "
        "أو وحدة الهوية، ولا يعني أن المواقع متزامنة تمامًا."
        if ar
        else "Note: proximity in time and place is a possible association only - not proof "
        "that the vessels met, communicated, travelled together or are the same vessel, "
        "and the positions are not necessarily simultaneous."
    )
    return SsbResult(
        "\n".join(lines),
        "SELECT pairs FROM fixes WHERE time delta <= X AND haversine <= Y (bounded)",
        fx["file_name"],
        fx["version_id"],
        fx["document_id"],
        fx["sheet"] or "",
        RELATIONSHIP_UNESTABLISHED,
    )


def _sighting_name_answer(
    vessel: S.Vessel | None,
    sightings: list[dict[str, Any]],
    fixes_vessel: list[S.Fix],
    lang: str,
    tables: dict[str, dict[str, Any]],
    query_name: str | None = None,
) -> SsbResult:
    """Name-based sighting evidence, always labelled as a lead, never identity."""
    ar = lang == "ar"
    assoc = name_associations(vessel, sightings, fixes_vessel) if vessel is not None else []
    name = (vessel.name if vessel is not None else query_name) or "?"
    if ar:
        lines = [
            f'مؤشر قائم على تطابق الاسم فقط — لا يثبت الهوية: {len(assoc)} مشاهدة سفينة تذكر "{name}". '
            "تطابق الاسم لا يثبت أن السفينة المشاهدة هي نفس السفينة المرتبطة بسجل MMSI المتعقب."
        ]
    else:
        lines = [
            f'NAME-ONLY LEAD — NOT IDENTITY: {len(assoc)} ship sightings mention "{name}". '
            "The name match does not establish that the sighted vessel is the same vessel as "
            "the tracked MMSI record."
        ]
    for r in assoc[:10]:
        at = _fmt(r["at"])
        if ar:
            lines.append(
                f"- {r['ship']} في {r['place']} ({at})، السجل {r['id']}: "
                f"{r['fixes_within_window']} نقطة AIS خلال ±6 ساعات "
                f"(الطريقة: {r['method']}، الثقة: {r['confidence']})"
            )
        else:
            lines.append(
                f"- {r['ship']} at {r['place']} ({at}), record {r['id']}: "
                f"{r['fixes_within_window']} AIS fixes within +/-6 h "
                f"(method: {r['method']}, confidence: {r['confidence']})"
            )
    lines.append(
        "العد خلال نافذة زمنية ارتباط محتمل فقط وليس رابطًا مؤكدًا."
        if ar
        else "The time-window count is a possible association only, never a confirmed link."
    )
    meta = tables.get("sightings") or tables.get("vessels") or {}
    return SsbResult(
        "\n".join(lines),
        "name association (normalized substring) over ship sightings - no identifier match",
        meta.get("file_name", "ship-sightings.csv"),
        meta.get("version_id", ""),
        meta.get("document_id", ""),
        meta.get("sheet") or "",
        RELATIONSHIP_UNESTABLISHED,
    )


def _invalid_identifier(question: str) -> tuple[str, str, str] | None:
    """An explicitly named MMSI/IMO that fails validation: (kind, value, reason)."""
    m = _NUMERIC_ID_Q.search(question)
    if not m:
        return None
    kind = m.group(1).upper()
    raw = western_digits(m.group(2))
    if kind == "MMSI" and not re.fullmatch(r"\d{9}", raw):
        return kind, raw, "mmsi_not_9_digits"
    if kind == "IMO" and (not re.fullmatch(r"\d{7}", raw) or not imo_check_digit(raw)):
        return kind, raw, "imo_bad_check_digit"
    return None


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
            else "لا توجد نقاط AIS متاحة لهذه السفينة في الفترة المطلوبة."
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
        # Always state the count: "were there gaps?" needs an explicit zero when
        # none were detected, not silence that looks like a missing answer.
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
            f"السفينة: {vessel.name or vessel.key} (مفتاح {vessel.key}، MMSI {vessel.mmsi or '-'}، IMO {vessel.imo or '-'})"
        )
        lines.append(f"الفترة: {_localised_period(label, lang)}؛ عدد نقاط AIS: {len(fixes)}")
        lines.append(f"أول رصد: {_fmt(span['first'])} عند {fixes[0].lat:.5f}, {fixes[0].lon:.5f}")
        lines.append(f"آخر رصد: {_fmt(span['last'])} عند {fixes[-1].lat:.5f}, {fixes[-1].lon:.5f}")
        lines.append(
            f"المسافة على المسار المرصود: {dist['track_km']} كم عبر {dist['fixes_used']} نقطة "
            f"(حساب هافرسين؛ المسافة المستقيمة بين الطرفين {dist['straight_km']} كم)"
        )
        if dist["sparse"]:
            lines.append("المسار متقطع (نقاط قليلة أو فجوات طويلة): ليس مسارًا كاملًا.")
        if speed["observations"]:
            lines.append(
                f"السرعة المسجلة: الأدنى {speed['min_kn']} عقدة، الأعلى {speed['max_kn']}، المتوسط {speed['mean_kn']} "
                f"({speed['observations']} قراءة؛ لا تُشتق سرعة من المواقع)"
            )
        else:
            lines.append("لا توجد قيم سرعة مسجلة: لا تُشتق سرعة من المسار.")
        # Always state the count: an explicit zero answers the question and is
        # never mistaken for an omitted or unretrieved result.
        lines.append(f"فجوات تتجاوز 6 ساعات: {len(gaps)}")
        for g in gaps[:5]:
            lines.append(
                f"  - من {_fmt(g['before'].at)} إلى {_fmt(g['after'].at)}: {g['minutes'] / 60:.1f} ساعة "
                "(نقص بيانات AIS وليس دليل نية)"
            )
        if visits:
            revisited = S.revisited_locations(fixes, radius_km=1.0)
            lines.append(
                f"مناطق البقاء المتميزة (1 كم): {len(visits)}؛ أعيدت زيارتها: {len(revisited)}"
            )
            for v in visits[:8]:
                lines.append(
                    f"  - {v['lat']:.5f}, {v['lon']:.5f} من {_fmt(v['first_at'])} إلى {_fmt(v['last_at'])}"
                )
        lines.append(
            "ملاحظة التغطية: هذه عينة SSB محدودة وتغطية AIS غير متساوية؛ لم يُستنتج أي موقع ولم تُنسب أي فجوة إلى سبب."
        )
    return "\n".join(lines)


_ST_TRACKED = re.compile(
    r"how many vessels|number of vessels|vessels are tracked|vessels tracked|"
    r"كم سفينة|عدد السفن",
    re.IGNORECASE,
)
_ST_TOP = re.compile(r"most (ais )?fix|highest.*(observation|fix)|أكثر.*(سفن|نقاط|رصد)", re.I)
_ST_FEWEST = re.compile(r"fewest|least (ais )?fix|lowest.*observation|أقل", re.I)
_ST_DIST = re.compile(r"distribution|per vessel|لكل سفينة|توزيع", re.I)
_ST_RECENT = re.compile(r"recent|last position|latest position|حديث|آخر موقع", re.I)
_ST_NOT_RECENT = re.compile(r"not reported|no recent|stale|لم تبلغ|لم تُرصد|منذ فترة", re.I)
_ST_EARLIEST = re.compile(r"earliest|latest observation|first and last|أقدم|أحدث", re.I)
_ST_DISTINCT = re.compile(r"distinct|unique|مميز|فريد", re.I)
_ST_GAP = re.compile(r"largest gap|biggest gap|largest.*reporting|أكبر فجوة", re.I)
_STATS_INTENT = re.compile(
    r"\b(distribution|per vessel)\b|توزيع|لكل سفينة|"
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
        f"التغطية: {agg['fixes']} نقطة AIS لـ {agg['vessels']} سفينة (MMSI مميز: {agg['mmsi']})؛ "
        f"من {_fmt(agg['first'])} إلى {_fmt(agg['last'])}؛ المصدر fixes.csv - عينة SSB محدودة وليست إجمالي النظام."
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
                f"جدول السفن المتتبعة (المصدر tracked-vessels): {len(vessels)} سجلًا؛ "
                f"{v_mmsi} MMSI مميزة؛ {v_imo} IMO مميزة.\n"
                f"بيانات نقاط AIS (المصدر fixes.csv): {agg['fixes']} نقطة؛ "
                f"{agg['mmsi']} MMSI مميزة؛ {agg['vessels']} سفينة ممثلة."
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
        label = ("الأقل" if few else "الأكثر") if ar else ("fewest" if few else "most")
        lines = [
            (f"السفن ذات {label} عدد نقاط AIS:" if ar else f"Vessels with the {label} AIS fixes:")
        ]
        lines += [f"- {name(k)} ({k}): {n}" for k, n in top]
        return "\n".join(lines) + "\n" + coverage
    if _ST_DIST.search(question):
        return (
            (
                (
                    f"توزيع نقاط AIS لكل سفينة: الأدنى {agg['per_vessel_min']}، الوسيط {agg['per_vessel_median']}، "
                    f"الأعلى {agg['per_vessel_max']}؛ عدد السفن {agg['vessels']}."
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
                f"سفن لم تُرصد خلال آخر 7 أيام قبل {_fmt(reference)}: {len(chosen)}"
                if ar
                else f"Vessels not observed in the last 7 days before {_fmt(reference)}: {len(chosen)}"
            )
        else:
            chosen = recent
            head = (
                f"سفن رُصدت خلال آخر 7 أيام قبل {_fmt(reference)}: {len(chosen)}"
                if ar
                else f"Vessels observed in the last 7 days before {_fmt(reference)}: {len(chosen)}"
            )
        lines = [head] + [f"- {name(k)}: {_fmt(d)}" for k, d in sorted(chosen.items())[:10]]
        return "\n".join(lines) + "\n" + coverage
    if _ST_EARLIEST.search(question):
        return (
            (
                (f"أقدم نقطة AIS: {_fmt(agg['first'])}؛ أحدث نقطة: {_fmt(agg['last'])}.")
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
                "السفن ذات أكبر فجوة AIS (بالدقائق):"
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
                    f"عناصر مميزة في العينة: {agg['vessels']} سفينة، {agg['mmsi']} MMSI، {len(imos)} IMO."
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
    r"أحداث.{0,30}(مرتبط|متصلة)|(مرتبط|متصلة).{0,30}أحداث",
    re.IGNORECASE,
)
_COORD = re.compile(
    r"(-?\d{1,3}(?:\.\d+)?)\s*(?:[,;،]|\s+)\s*(-?\d{1,3}(?:\.\d+)?)"
)
_COORD_CONTEXT = re.compile(r"coordinate|coordinates|lat|lon|إحداثيات|خط العرض|خط الطول", re.I)
# Arabic spelled numbers used in radius questions ("خمسة كيلومترات").
_AR_NUM = {
    "خمسة": 5,
    "عشرة": 10,
    "عشر": 10,
    "واحد": 1,
    "اثنين": 2,
    "ثلاثة": 3,
    "اربعة": 4,
    "أربعة": 4,
}
_RADIUS = re.compile(
    r"(?:within|radius(?: of)?|inside|داخل|بنصف قطر|على بعد|ضمن)\s*"
    r"(?P<n>\d+(?:\.\d+)?|خمسة|عشرة|عشر|واحد|اثنين|ثلاثة|اربعة|أربعة)\s*"
    r"(km|kilomet(?:er|re)s?|كم|كيلومتر|كيلومترات)",
    re.IGNORECASE,
)
_BBOX = re.compile(
    r"bounding box|bbox|rectangle|box\b|مستطيل|صندوق|منطقة محددة|بين خط", re.IGNORECASE
)
# Range forms: "latitude 9-11 and longitude 19-21" / "latitude 9 to 11 and longitude 19 to 21"
_LAT_RANGE = re.compile(
    r"lat(?:itude)?\s*(-?\d{1,3}(?:\.\d+)?)\s*(?:-|to|..|إلى)\s*(-?\d{1,3}(?:\.\d+)?)",
    re.I,
)
_LON_RANGE = re.compile(
    r"lon(?:gitude)?\s*(-?\d{1,3}(?:\.\d+)?)\s*(?:-|to|..|إلى)\s*(-?\d{1,3}(?:\.\d+)?)",
    re.I,
)
_NAMED_AREA = re.compile(
    r"red sea|gulf of suez|suez canal|bab[ -]el[ -]mandeb|mediterranean|egyptian eez|"
    r"البحر الأحمر|خليج السويس|قناة السويس|باب المندب|البحر المتوسط|المنطقة الاقتصادية المصرية",
    re.IGNORECASE,
)
# A named area only becomes a geometry request when the question asks for positions
# in it - not when it asks what a report says about it.
_AREA_SPATIAL = re.compile(
    r"\b(vessels?|ships?|observations?|fixes?|records?|positions?|contacts?|inside|within|"
    r"near|passed through|enter(?:ed)?)\b|سفن|السفن|داخل|ضمن|بالقرب|نقاط|مواقع|سجلات|عبر",
    re.IGNORECASE,
)
_AREA_REPORTING = re.compile(
    r"\b(reports?|reported|information|says?|say|discuss(?:es|ed)?|mentions?|summari[sz]e|"
    r"according)\b|تقرير|التقرير|معلومات|يقول|ذكر|تلخيص|لخص|وفق",
    re.IGNORECASE,
)
_PROXIMITY = re.compile(
    r"near each other|proximity|close to each other|nearby at compatible times|"
    r"observed nearby|compatible times|بالقرب من بعض|قرب بعضها|في أوقات متوافقة",
    re.IGNORECASE,
)


def _is_geo_question(question: str) -> bool:
    """Radius, box or explicit coordinate-range question (range implies a box)."""
    return bool(
        _BBOX.search(question)
        or _RADIUS.search(question)
        or (_LAT_RANGE.search(question) and _LON_RANGE.search(question))
    )


def _is_box_question(question: str) -> bool:
    """A box question may omit the words 'bounding box' when ranges are given."""
    return bool(
        _BBOX.search(question)
        or (_LAT_RANGE.search(question) and _LON_RANGE.search(question))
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
    # Range/bbox form: "latitude 9-11 and longitude 19-21" -> two corner points.
    if not out:
        lat_m = _LAT_RANGE.search(question)
        lon_m = _LON_RANGE.search(question)
        if lat_m and lon_m:
            a_lat, b_lat = float(lat_m.group(1)), float(lat_m.group(2))
            a_lon, b_lon = float(lon_m.group(1)), float(lon_m.group(2))
            if (
                -90 <= a_lat <= 90
                and -90 <= b_lat <= 90
                and -180 <= a_lon <= 180
                and -180 <= b_lon <= 180
            ):
                out = [(a_lat, a_lon), (b_lat, b_lon)]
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
    if _is_box_question(question) and len(pts) >= 2:
        (a_lat, a_lon), (b_lat, b_lon) = pts[0], pts[1]
        lat0, lat1 = sorted((a_lat, b_lat))
        lon0, lon1 = sorted((a_lon, b_lon))
        sel = S.in_bbox(pool, lat0, lon0, lat1, lon1)
        what = (
            f"المنطقة: خط عرض {lat0}..{lat1}، خط طول {lon0}..{lon1}"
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
        raw = m.group("n")
        radius = float(_AR_NUM.get(raw, raw))
        lat, lon = pts[0]
        sel = S.within_radius(pool, lat, lon, radius)
        what = (
            f"دائرة نصف قطرها {radius:g} كم حول {lat}, {lon}"
            if ar
            else f"Within {radius:g} km of {lat}, {lon}"
        )
        sql = f"SELECT * FROM fixes WHERE ... haversine <= {radius} around ({lat}, {lon})"
    by_vessel: dict[str, int] = {}
    for f in sel:
        by_vessel[f.vessel_key] = by_vessel.get(f.vessel_key, 0) + 1
    span = S.time_span(sel)
    head = (
        f"{what}: {len(sel)} نقطة AIS من {len(by_vessel)} سفينة"
        if ar
        else f"{what}: {len(sel)} AIS fixes from {len(by_vessel)} vessels"
    )
    lines = [head]
    if sel:
        lines.append(

                f"من {_fmt(span['first'])} إلى {_fmt(span['last'])}؛ "
                f"الفترة المطلوبة: {_localised_period(label, lang)}"
                if ar
                else f"{_fmt(span['first'])} to {_fmt(span['last'])}; requested period: {label}"

        )
        lines += [f"- {k}: {n}" for k, n in sorted(by_vessel.items(), key=lambda kv: -kv[1])[:8]]
    lines.append(
        "ملاحظة: الإحداثيات هي مواقع AIS المسجلة؛ لا يُستنتج منها أي حد بحري رسمي."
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
    r"not ingested|not indexed|not included|missing|غير المدرجة|غير مدرجة|غير مضمنة|المفقودة|غير المتاحة",
    re.IGNORECASE,
)
_DERIVED_Q = re.compile(r"derived|export|مشتقة|تصدير", re.IGNORECASE)
_DUPLICATES_Q = re.compile(r"duplicat|redundant|مكرر|مكررة|التكرار", re.IGNORECASE)
_OPERATIONAL_Q = re.compile(
    r"operational|source runs|collection job|تشغيلية|وظائف الجمع|حالة الجمع", re.IGNORECASE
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
    "ingested": ("ingested", "مُدرجة"),
    "not_ingested": ("not ingested", "غير مُدرجة"),
    "derived": ("derived export", "تصدير مشتق"),
    "operational": ("operational metadata", "بيانات تشغيلية"),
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
        s = f"- {e['dataset_id']} - {desc}: {ing} مُدرجة"
        if avail is not None:
            s += f" من {avail} متاحة في العينة"
        if src:
            s += f" (إجمالي المصدر {src})"
        s += f" [{st}]"
        if langs:
            s += f"؛ اللغات: {', '.join(langs)}"
        if e.get("duplicate_of") and e["ingestion_status"] == "derived":
            s += f"؛ مشتق من {e['duplicate_of']}"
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
            "مخزون مجموعات بيانات SSB: ما هو مُدرج وما هو متاح وغير مُدرج (من فهرس البيانات ومستندات قاعدة المعرفة):"
            if ar
            else "SSB dataset inventory: what is ingested and what is available but not ingested "
            "(from the dataset catalogue and the document registry):"
        ),
        "vessel": (
            "مجموعات بيانات SSB المتعلقة بالسفن:" if ar else "SSB datasets related to vessels:"
        ),
        "not_ingested": (
            "مجموعات بيانات SSB المتاحة في العينة وغير مُدرجة:"
            if ar
            else "SSB datasets available in the sample but NOT ingested:"
        ),
        "derived": (
            "ملفات SSB المشتقة (ليست بيانات مستقلة):"
            if ar
            else "SSB derived exports (not independent data):"
        ),
        "duplicates": ("ملفات SSB المكررة أو الجزئية:" if ar else "SSB duplicate or subset files:"),
        "operational": (
            "بيانات SSB التشغيلية (منفصلة عن الاسترجاع العادي):"
            if ar
            else "SSB operational metadata (kept out of ordinary retrieval):"
        ),
    }
    lines = [titles.get(view, titles["all"])]
    if view == "all":
        group = [e for e in entries if e["ingestion_status"] == "ingested"]
        if group:
            lines.append("مُدرجة:" if ar else "Ingested:")
            lines += [_entry_line(e, lang) for e in group]
        not_ing = [e for e in entries if e["ingestion_status"] == "not_ingested"]
        lines.append(
            (f"غير مُدرجة ({len(not_ing)}): " if ar else f"Not ingested ({len(not_ing)}): ")
            + ", ".join(e["dataset_id"] for e in not_ing)
        )
        der = [e for e in entries if e["ingestion_status"] == "derived"]
        if der:
            lines.append(
                (f"ملفات مشتقة ({len(der)}): " if ar else f"Derived exports ({len(der)}): ")
                + ", ".join(f"{e['dataset_id']} ({e.get('available_count')})" for e in der)
            )
        dup = [
            e
            for e in entries
            if e.get("duplicate_of") and e.get("source_type") == "record_collection"
        ]
        if dup:
            lines.append(

                    f"ملفات مكررة ({len(dup)}): نسخ JSONL لكل مجموعة هي نسخ مطابقة من documents.jsonl، لا تُدرج مرتين."
                    if ar
                    else f"Duplicate files ({len(dup)}): the per-category JSONL copies are exact copies "
                    "of documents.jsonl and are not ingested twice."

            )
        ops = [e for e in entries if e["ingestion_status"] == "operational"]
        if ops:
            lines.append(
                (f"تشغيلية ({len(ops)}): " if ar else f"Operational ({len(ops)}): ")
                + ", ".join(e["dataset_id"] for e in ops)
                + (
                    " - مخزنة وليست معرفة للمستخدم."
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
            lines.append("- لا توجد" if ar else "- none")
        lines += [_entry_line(e, lang) for e in sel]
    lines.append(

            "المصدر: dataset_catalog.json المولد من manifest.json وdocuments.jsonl، مع سجل المستندات الحي. "
            "الأعداد أعداد العينة وليست إجمالي نظام SSB الأصلي."
            if ar
            else "Provenance: dataset_catalog.json generated from manifest.json and documents.jsonl, "
            "merged with the live document registry. Counts are SAMPLE counts, never the upstream "
            "SSB totals."

    )
    return "\n".join(lines)


def compute(
    question: str,
    lang: str,
    roles: list[int],
    session: Session,
    storage: LocalStorage,
    *,
    verify_points: Callable[[str], tuple[int, int]] | None = None,
) -> SsbResult | None:
    """Deterministic SSB answer for a recognised question, else ``None``."""
    # Phase 3.1 routing table: registry-backed answers first, then table-backed
    # families (see the grouped regex block near _VESSEL_TOPIC).
    if _DOC_INVENTORY_Q.search(question):
        doc = _documentation_inventory(session, roles, lang, verify_points)
        if doc is not None:
            return doc
    if _REGISTRY_TOTAL_Q.search(question):
        total = _registry_total(session, roles, lang)
        if total is not None:
            return total
    if _NAME_LOOKUP_Q.search(question):
        lookup = _named_vessel_lookup(question, lang, session, roles, storage)
        if lookup is not None:
            return lookup
    if _UPSTREAM_Q.search(question):
        upstream = _upstream_answer(session, roles, lang, question)
        if upstream is not None:
            return upstream
    if _AMBIGUOUS_Q.search(question):
        ambiguous = _ambiguous_inventory(session, roles, lang, storage)
        if ambiguous is not None:
            return ambiguous
    from app.ssb import inventory as INV

    if INV.parse_request(question) is not None:
        inv = INV.answer(
            question,
            lang,
            session,
            roles,
            storage,
            not_ingested=[
                str(e.get("dataset_id"))
                for e in dataset_inventory(session, roles)
                if e.get("ingestion_status") == "not_ingested"
            ],
        )
        if inv is not None:
            return SsbResult(
                inv.text,
                inv.sql,
                inv.source_file,
                inv.source_version,
                inv.source_document,
                inv.source_sheet,
            )
    if _DATASET_QUESTION.search(question):
        # A vessel-specific question ("what data is available for MSC LEA II?") or a
        # numeric/content question about a named dataset's records is NOT an inventory
        # request - let the structured/vessel handlers answer it.
        vessel_named = bool(_VESSEL_NAMED.search(question)) and not re.search(
            r"\bwhich datasets?\b|ما هي (مجموعات )?البيانات", question, re.I
        )
        content_q = bool(_DATASET_CONTENT.search(question)) and bool(
            re.search(
                r"\b(dataset|fixes|tracked|events|sightings|contacts|ais)\b|"
                r"بيانات|نقاط|سفن|أحداث|تتبع",
                question,
                re.I,
            )
        )
        inventory_explicit = bool(
            re.search(
                r"\bingested|not ingested|inventory|available datasets?|datasets? available|"
                r"مجموعات البيانات|ما هي (مجموعات )?البيانات|مُدرجة|غير مُدرجة|جرد\b",
                question,
                re.I,
            )
        )
        if not vessel_named and not (content_q and not inventory_explicit):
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
    bad = _invalid_identifier(question)
    if bad is not None and "vessels" in tables:
        kind, raw, reason = bad
        if lang == "ar":
            text = (
                f"{kind} {raw} غير صالح: يجب أن يكون MMSI من 9 أرقام."
                if reason == "mmsi_not_9_digits"
                else f"IMO {raw} غير صالح: يجب أن يكون من 7 أرقام مع رقم تحقق صحيح."
            ) + " لا تُسند هوية سفينة من معرّف غير صالح."
        else:
            text = (
                f"{kind} {raw} is invalid: MMSI must be exactly 9 digits."
                if reason == "mmsi_not_9_digits"
                else f"IMO {raw} is invalid: 7 digits with a valid check digit are required."
            ) + " No vessel identity is assigned from an invalid identifier."
        tv = tables["vessels"]
        return SsbResult(
            text,
            "identifier validation (no lookup executed)",
            tv["file_name"],
            tv["version_id"],
            tv["document_id"],
            tv["sheet"] or "",
            NO_MATCH,
        )
    if _EVENT_COUNT.search(question) and _COUNT.search(question) and "events" in tables:
        rows = tables["events"]["rows"]
        kind = _match_event_kind(question, rows)
        res = S.count_events(rows, kind)
        if kind:
            text = (
                f"Vessel events of type {kind}: {res['count']} (SSB sample)"
                if lang == "en"
                else f"أحداث السفن من نوع {kind}: {res['count']} (عينة SSB)"
            )
        else:
            top = ", ".join(f"{k}: {n}" for k, n in list(res["by_kind"].items())[:10])
            text = (
                f"Vessel events in the SSB sample ({res['count']}): {top}"
                if lang == "en"
                else f"أحداث السفن في عينة SSB ({res['count']}): {top}"
            )
        sql = "SELECT kind, count(*) FROM vessel_events GROUP BY kind" + (
            f" HAVING kind = '{kind}'" if kind else ""
        )
        ev = tables["events"]
        return SsbResult(
            text, sql, ev["file_name"], ev["version_id"], ev["document_id"], ev["sheet"] or ""
        )
    if _EVENT_KIND_COUNTS_Q.search(question) and "events" in tables:
        return _event_kind_counts(tables["events"]["rows"], lang, tables["events"])

    # Tracked-vessels dataset stats (distinct counts / record counts); never
    # confuse the vessel table with the AIS fixes table.
    if (
        "vessels" in tables
        and re.search(
            r"\b(tracked[- ]?vessels?|vessel records?)\b|السفن المتتبعة|سجلات السفن",
            question,
            re.I,
        )
        and re.search(
            r"\b(how many|count|number of|distinct|records?|exist)\b|"
            r"كم|عدد|مميز|مميزة|سجل|سجلات|موجودة",
            question,
            re.I,
        )
    ):
        vessels_all = _vessels(tables)
        v_mmsi = len({v.mmsi for v in vessels_all if v.mmsi})
        v_imo = len({v.imo for v in vessels_all if v.imo})
        v_names = len({(v.name or "").strip().lower() for v in vessels_all if v.name})
        ar = lang == "ar"
        if re.search(r"\bimo\b", question, re.I):
            text = (
                f"عدد معرفات IMO المميزة في tracked-vessels: {v_imo} "
                f"(من أصل {len(vessels_all)} سجل)."
                if ar
                else f"Distinct IMO identifiers in tracked-vessels: {v_imo} "
                f"(across {len(vessels_all)} records)."
            )
        elif re.search(r"\bmmsi\b", question, re.I):
            text = (
                f"عدد معرفات MMSI المميزة في tracked-vessels: {v_mmsi} "
                f"(من أصل {len(vessels_all)} سجل)."
                if ar
                else f"Distinct MMSI identifiers in tracked-vessels: {v_mmsi} "
                f"(across {len(vessels_all)} records)."
            )
        else:
            text = (
                f"سجلات tracked-vessels: {len(vessels_all)} سجلًا؛ {v_mmsi} MMSI مميز؛ "
                f"{v_imo} IMO مميز؛ {v_names} اسمًا مميزًا."
                if ar
                else f"Tracked-vessels records: {len(vessels_all)} records; "
                f"{v_mmsi} distinct MMSI; {v_imo} distinct IMO; {v_names} distinct names."
            )
        text += (
            "\nالمصدر: tracked-vessels.csv (عينة SSB محدودة)."
            if ar
            else "\nSource: tracked-vessels.csv (capped SSB sample)."
        )
        tv = tables["vessels"]
        return SsbResult(
            text,
            "SELECT count(*), count(DISTINCT mmsi), count(DISTINCT imo) FROM tracked_vessels",
            tv["file_name"],
            tv["version_id"],
            tv["document_id"],
            tv["sheet"] or "",
        )

    # AIS-fixes dataset stats (explicit dataset mention); never confuse with
    # tracked-vessels. Geo/proximity questions are handled by the geo branch.
    if (
        "fixes" in tables
        and re.search(
            r"\b(ais\s+fix|fixes dataset|ais fixes|fixes)\b|نقاط\s+AIS|سجلات\s+AIS|بيانات\s+AIS",
            question,
            re.I,
        )
        and re.search(
            r"\b(how many|count|number of|distinct|records?|represented|exist)\b|"
            r"كم|عدد|مميز|مميزة|سجل|سجلات|موجودة",
            question,
            re.I,
        )
        and not (_is_geo_question(question) or _coords(question))
    ):
        fixes_all = S.parse_fixes(tables["fixes"]["rows"])
        vessels_all = _vessels(tables)
        named, _c = _find_vessel(question, vessels_all)
        if named is None and fixes_all:
            agg = S.vessel_aggregates(fixes_all)
            ar = lang == "ar"
            if re.search(r"\bvessel keys?\b|\bkeys?\b|مفاتيح السفن", question, re.I):
                metric = (
                    f"عدد مفاتيح السفن المميزة في AIS fixes: {agg['vessels']}."
                    if ar
                    else f"Distinct vessel keys in AIS fixes: {agg['vessels']}."
                )
            elif re.search(r"\bmmsi\b", question, re.I):
                metric = (
                    f"عدد معرفات MMSI المميزة في AIS fixes: {agg['mmsi']} "
                    f"(من أصل {agg['fixes']} نقطة و{agg['vessels']} سفينة)."
                    if ar
                    else f"Distinct MMSI identifiers in AIS fixes: {agg['mmsi']} "
                    f"(across {agg['fixes']} fixes, {agg['vessels']} vessels)."
                )
            elif re.search(r"\bvessels?\b|سفن|السفن", question, re.I):
                metric = (
                    f"السفن الممثلة في AIS fixes: {agg['vessels']} سفينة مميزة "
                    f"(معرفات MMSI المميزة: {agg['mmsi']}) ضمن {agg['fixes']} نقطة."
                    if ar
                    else f"Vessels represented in AIS fixes: {agg['vessels']} distinct vessels "
                    f"(distinct MMSI: {agg['mmsi']}) across {agg['fixes']} fixes."
                )
            else:
                metric = (
                    f"نقاط AIS: {agg['fixes']} (من {agg['vessels']} سفينة، "
                    f"معرفات MMSI المميزة: {agg['mmsi']})."
                    if ar
                    else f"AIS fixes: {agg['fixes']} fixes (from {agg['vessels']} vessels, "
                    f"distinct MMSI: {agg['mmsi']})."
                )
            coverage = (
                f"التغطية: {agg['fixes']} نقطة AIS لـ {agg['vessels']} سفينة "
                f"(معرفات MMSI المميزة: {agg['mmsi']})؛ من {_fmt(agg['first'])} إلى "
                f"{_fmt(agg['last'])}؛ المصدر fixes.csv - عينة SSB محدودة، "
                "وليست إجماليات النظام الأصلي."
                if ar
                else f"Coverage: {agg['fixes']} AIS fixes for {agg['vessels']} vessels "
                f"(distinct MMSI: {agg['mmsi']}); {_fmt(agg['first'])} to {_fmt(agg['last'])}; "
                "source fixes.csv - capped SSB sample, not the upstream totals."
            )
            fx = tables["fixes"]
            return SsbResult(
                metric + "\n" + coverage,
                "aggregate over fixes (count distinct vessel_key/mmsi)",
                fx["file_name"],
                fx["version_id"],
                fx["document_id"],
                fx["sheet"] or "",
            )

    if _CATEGORY_Q.search(question):
        entries = dataset_inventory(session, roles)
        if entries:
            return _category_counts_answer(entries, lang)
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
    if "fixes" not in tables:
        return None
    fixes_all = S.parse_fixes(tables["fixes"]["rows"])
    if not fixes_all:
        return None
    vessels = _vessels(tables)
    vessel, candidates = _find_vessel(question, vessels)
    fx = tables["fixes"]
    # Temporal and events-near families do not need a vessel intent: handle them
    # before the intent gate so a plain "events near X" is never dropped.
    if (
        _LIVE_TIME_Q.search(question)
        or _COVERAGE_Q.search(question)
        or re.search(r"\b20\d{2}-\d{2}(-\d{2})?\b", question)
    ):
        dataset = _coverage_dataset(question)
        if dataset == "gnss":
            fix_lines, _, fix_meta = _dataset_coverage(
                session, roles, storage, "fixes", fixes_all, fx
            )
            return _coverage_answer(
                question,
                lang,
                "observations/gps",
                [
                    "observations/gps: not ingested.",
                    "AIS fixes coverage (reference only):",
                    *fix_lines[1:],
                ],
                fix_meta,
                True,
                ingested=False,
            )
        coverage, ranges, meta = _dataset_coverage(
            session,
            roles,
            storage,
            dataset,
            fixes_all if dataset == "fixes" else None,
            fx if dataset == "fixes" else None,
        )
        live = bool(_LIVE_TIME_Q.search(question))
        outside = _requested_date_outside(question, ranges)
        if live or outside or _COVERAGE_Q.search(question):
            return _coverage_answer(
                question, lang, dataset, coverage, meta, live, range_request=not (live or outside)
            )
    if _EVENTS_NEAR_Q.search(question) and "events" in tables:
        return _events_near(
            question, lang, tables["events"]["rows"], fixes_all, vessels, tables["events"]
        )
    if vessel is None and candidates and not _PROXIMITY.search(question):
        # An ambiguous name is clarified before any intent branch can guess.
        names = ", ".join(sorted({c.name or c.key for c in candidates})[:6])
        text = (
            f"Several vessels match: {names}. Say which one (MMSI, IMO or exact name)."
            if lang == "en"
            else f"عدة سفن تطابق: {names}. حدد أيها (MMSI أو IMO أو الاسم الدقيق)."
        )
        return SsbResult(
            text,
            "vessel-identity",
            "tracked-vessels.csv",
            tables["vessels"]["version_id"],
            tables["vessels"]["document_id"],
            "",
        )
    intent = _intent(question)
    if intent is None:
        return None
    if _is_geo_question(question) and not _coords(question):
        msg = (
            "The coordinates are missing or invalid: give latitude -90..90 and "
            'longitude -180..180, e.g. "within 10 km of 27.5, 33.0".'
            if lang == "en"
            else "الإحداثيات ناقصة أو غير صحيحة: خط العرض -90..90 وخط الطول -180..180، "
            'مثل "داخل 10 كم من 27.5, 33.0".'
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
    if (
        area
        and not _coords(question)
        and _AREA_SPATIAL.search(question)
        and not _AREA_REPORTING.search(question)
    ):
        msg = (
            f"No documented boundary geometry is available for {area.group(0)}: give a "
            "bounding box or a radius around coordinates."
            if lang == "en"
            else f"لا توجد حدود موثقة لمنطقة {area.group(0)}: أعطِ مستطيلًا محددًا أو نصف قطر حول إحداثيات."
        )
        return SsbResult(
            msg,
            "geographic boundary unavailable",
            fx["file_name"],
            fx["version_id"],
            fx["document_id"],
            fx["sheet"] or "",
        )
    if _is_geo_question(question) and _coords(question):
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
            # All-vessel discovery (bounded) instead of asking for two names;
            # with one named vessel the pairs are restricted to it.
            return _all_vessel_proximity_answer(
                question,
                lang,
                fixes_all,
                vessels,
                fx,
                focus=candidates[0] if candidates else None,
            )
        a, b = candidates[0], candidates[1]
        fa = [f for f in fixes_all if f.vessel_key == a.key or (a.mmsi and f.mmsi == a.mmsi)]
        fb = [f for f in fixes_all if f.vessel_key == b.key or (b.mmsi and f.mmsi == b.mmsi)]
        pairs = S.vessel_proximity(fa, fb, max_delta_minutes=30, radius_km=2)
        head = (
            f"Compared {a.name or a.key} and {b.name or b.key}: {len(pairs)} position pairs "
            "within 30 minutes and 2 km."
            if lang == "en"
            else f"مقارنة {a.name or a.key} و{b.name or b.key}: {len(pairs)} زوجًا من المواقع "
            "خلال 30 دقيقة و2 كم."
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
            else "ملاحظة: التطابق الزمني والمكاني ارتباط محتمل وليس دليلًا على وحدة الهوية أو الجهة."
        )
        return SsbResult(
            "\n".join(lines),
            "proximity join on fixes",
            fx["file_name"],
            fx["version_id"],
            fx["document_id"],
            fx["sheet"] or "",
        )
    if vessel is None:
        if _VISIT_Q.search(question):
            msg = (
                "حدد السفينة بالاسم أو MMSI/IMO لعرض الزيارات والمواقع."
                if lang == "ar"
                else "Which vessel? Give a name, MMSI or IMO to list visits and locations."
            )
            return SsbResult(
                msg,
                "vessel required",
                tables["fixes"]["file_name"],
                tables["fixes"]["version_id"],
                tables["fixes"]["document_id"],
                tables["fixes"]["sheet"] or "",
            )
        if _SIGHTING_NAME_Q.search(question) and "sightings" in tables:
            low = question.casefold()
            names = sorted(
                {str(r.get("ship")) for r in tables["sightings"]["rows"] if r.get("ship")},
                key=len,
                reverse=True,
            )
            match = next((n for n in names if n.casefold() in low), None)
            if match:
                return _sighting_name_answer(
                    None,
                    tables["sightings"]["rows"],
                    fixes_all,
                    lang,
                    tables,
                    query_name=match,
                )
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
            else f"لا يمكن تحديد الفترة: {problem}."
        )
        return SsbResult(
            text,
            "period",
            tables["fixes"]["file_name"],
            tables["fixes"]["version_id"],
            tables["fixes"]["document_id"],
            tables["fixes"]["sheet"] or "",
        )
    if _GAP_CAUSE_Q.search(question):
        return _gap_cause_answer(vessel, S.ordered(fixes_vessel), lang, tables["fixes"])
    if _VISIT_Q.search(question):
        return _visits_answer(
            vessel,
            fixes_vessel,
            (tables.get("events") or {}).get("rows") or [],
            lang,
            tables["fixes"],
        )
    if _SIGHTING_NAME_Q.search(question) and "sightings" in tables:
        return _sighting_name_answer(
            vessel, tables["sightings"]["rows"], fixes_vessel, lang, tables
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
                else f"أحداث السفينة {vessel.name or vessel.key} ({vessel.key}) المطابقة بالمعرّف الدقيق: {len(matched)}"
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
                else f"- {e.get('kind')} في {_fmt(at)}: {near} نقطة AIS خلال ±6 ساعات"
            )
        lines.append(
            (
                f"Events without vessel_key/MMSI: {no_key}. The identifier match is exact; the "
                "time-window count is only a possible association, not a causal link."
            )
            if lang == "en"
            else (
                f"أحداث بلا vessel_key/MMSI: {no_key}. مطابقة المعرّف دقيقة؛ أما العد خلال نافذة "
                "زمنية فهو ارتباط محتمل وليس علاقة سببية."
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
                f"ارتباطات محتملة بالاسم (وليست هوية مؤكدة): {len(possible)} مشاهدة سفينة تذكر "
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
                    f"- {r['ship']} في {r['place']} ({_fmt(r['at'])})، السجل {r['id']}: "
                    f"{r['fixes_within_window']} نقطة AIS خلال ±6 ساعات "
                    f"(الطريقة: {r['method']}، الثقة: {r['confidence']})"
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
    if intent == "first_last" and fixes:
        # A direct answer for "latest/first AIS fix" instead of the full history dump.
        latest = re.search(r"\blatest\b|most recent|\blast\b|أحدث|احدث|آخر|اخر", question, re.I)
        fix = fixes[-1] if latest else fixes[0]
        when = _fmt(fix.at)
        ident = f"MMSI {vessel.mmsi}" if vessel.mmsi else (f"IMO {vessel.imo}" if vessel.imo else "")
        who = f"{vessel.name or vessel.key}" + (f" ({ident})" if ident else "")
        text = (
            f"{'Latest' if latest else 'Earliest'} AIS fix for {who}: {when} at "
            f"{fix.lat:.5f}, {fix.lon:.5f} ({len(fixes)} fixes for this vessel in range)."
            if lang == "en"
            else f"{'أحدث' if latest else 'أقدم'} تثبيت AIS للسفينة {who}: {when} عند "
            f"{fix.lat:.5f}, {fix.lon:.5f} ({len(fixes)} تثبيتًا لهذه السفينة في النطاق)."
        )
        return SsbResult(
            text,
            sql,
            tables["fixes"]["file_name"],
            tables["fixes"]["version_id"],
            tables["fixes"]["document_id"],
            tables["fixes"]["sheet"] or "",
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
                + ("Fixes per day: " if lang == "en" else "النقاط لكل يوم: ")
                + ", ".join(f"{d}: {n}" for d, n in acts.items())
            )
        if intent == "count":
            head = "Number of AIS fixes: " if lang == "en" else "عدد نقاط AIS: "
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
