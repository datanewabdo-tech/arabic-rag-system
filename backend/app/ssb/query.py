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
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentRole, DocumentVersion, TableRecord
from app.ingestion.stages.tables import duckdb_key
from app.services.storage import LocalStorage
from app.ssb import structured as S

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
MONTHS_AR = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "مايو": 5, "يونيو": 6,
    "يوليو": 7, "أغسطس": 8, "اغسطس": 8, "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10,
    "نوفمبر": 11, "ديسمبر": 12,
}

_INTENTS = (
    (
        "movement",
        r"movement|history|track|route|trajectory|positions?|where was|where is|"
        r"حركة|تحرك|سجل|تتبع|مسار|أين|اين|مواقع|المواقع",
    ),
    ("first_last", r"\bfirst\b|\blast\b|أول|آخر|اول|اخر"),
    (
        "count",
        r"how many.{0,25}(fix|position)|number of (fix|position)|fix(es)? count|"
        r"كم عدد|عدد النقاط",
    ),
    ("distance", r"distance|مسافة"),
    ("speed", r"\bspeed\b|\bsog\b|السرعة"),
    ("gaps", r"\bgap|gaps|انقطاع|فجوة|فجوات"),
    ("visited", r"visit|revisit|return|previously|زار|سبق|عادت|عاد"),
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
}
#: Questions about which datasets the SSB knowledge base contains.
_DATASET_QUESTION = re.compile(
    r"\b(datasets?|data sets?|which data|what data)\b|"
    r"(مجموعات البيانات|البيانات المتاحة|ما هي البيانات|أي البيانات)",
    re.IGNORECASE,
)
_VESSEL_TOPIC = re.compile(
    r"\bvessel|\bship|\bais\b|\bmmsi\b|\bimo\b|سفين|السفن|المراكب", re.IGNORECASE
)
#: Short descriptions of the SSB dataset families (from the sample's
#: DATA_DICTIONARY.md); unknown kinds fall back to a generic label.
_DATASET_DESC = {
    "observations/news": ("news items", "أخبار"),
    "observations/telegram": ("Telegram posts", "منشورات تليجرام"),
    "observations/taranis": ("Taranis / X items", "عناصر تيرانيس / إكس"),
    "observations/strike": ("strike reports", "تقارير ضربات"),
    "observations/conflict": ("conflict reports", "تقارير صراع"),
    "observations/maritime": ("maritime (UKMTO-style) alerts", "تنبيهات بحرية"),
    "observations/alert": ("air-raid alerts", "تنبيهات غارات"),
    "observations/gps": ("GNSS interference cells", "خلايا تشويش GNSS"),
    "observations/gps-event": ("GNSS spoofing/jamming events", "أحداث انتحال/تشويش GNSS"),
    "observations/flight": ("aircraft positions", "مواقع الطائرات"),
    "observations/drone": ("drone tracks", "مسارات الطائرات المسيرة"),
    "observations/thermal": ("thermal detections", "رصد حراري"),
    "observations/ship": ("ship positions", "مواقع السفن"),
    "observations/market": ("market snapshots", "لقطات السوق"),
    "vessels/": ("tracked vessels", "سفن متتبعة"),
    "vessel_events/": ("vessel events", "أحداث السفن"),
    "area_contacts/": ("Egypt-waters AIS contacts", "جهات اتصال AIS في المياه المصرية"),
    "area_sweeps/": ("AIS area sweeps", "مسوحات مناطق AIS"),
    "ship_sightings/": ("naval ship sightings", "مشاهدات سفن بحرية"),
    "ais_contacts/": ("military AIS contacts", "جهات اتصال AIS عسكرية"),
    "screening_alert_state/": ("vessel screening states", "حالات فحص السفن"),
    "vessel_tracks/": ("downsampled AIS tracks", "مسارات AIS مختصرة"),
    "place_cache/": ("geocoded place names", "أسماء أماكن مرمزة"),
    "map_events/": ("map events", "أحداث الخريطة"),
    "reports": ("generated reports (DOCX)", "تقارير منشأة (DOCX)"),
    "documentation": ("sample documentation", "توثيق العينة"),
    "structured tables": ("queryable structured tables", "جداول منظمة قابلة للاستعلام"),
}


def dataset_inventory(session: Session, roles: list[int]) -> list[dict[str, Any]]:
    """What SSB datasets this knowledge base actually contains, from its documents.

    Computed from the ingested documents (never from a vector-search result and
    never from a hard-coded list), so it stays correct as the corpus changes.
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
    groups: dict[str, dict[str, Any]] = {}
    for key, meta, languages in rows:
        ssb = (meta or {}).get("ssb") or {}
        if key.startswith("ssb:report:"):
            name = "reports"
        elif key.startswith("ssb:doc:"):
            name = "documentation"
        elif key.startswith("ssb:table:"):
            name = "structured tables"
        else:
            coll = ssb.get("collection") or "?"
            kind = ssb.get("kind") or ""
            name = f"{coll}/{kind}" if kind else f"{coll}/"
        g = groups.setdefault(
            name, {"dataset": name, "records": 0, "languages": set(), "first": None, "last": None}
        )
        g["records"] += 1
        g["languages"].update(languages or [])
        when = ssb.get("occurred_at") or ssb.get("recorded_at")
        if when:
            g["first"] = min(g["first"] or when, when)
            g["last"] = max(g["last"] or when, when)
    return sorted(groups.values(), key=lambda g: (-g["records"], g["dataset"]))
_EVENT_COUNT = re.compile(
    r"(vessel\s+events?|\bevents?\b|أحداث|حدث)", re.IGNORECASE
)
_COUNT = re.compile(r"how many|count|number of|كم عدد|عدد", re.IGNORECASE)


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
        end = datetime(int(iso[1][0]), int(iso[1][1]), int(iso[1][2]), tzinfo=UTC) + timedelta(days=1)
        return start, end, f"{iso[0][0]}-{iso[0][1]}-{iso[0][2]} to {iso[1][0]}-{iso[1][1]}-{iso[1][2]}", None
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


def _history_answer(
    vessel: S.Vessel, fixes: list[S.Fix], start: datetime | None, end: datetime | None,
    label: str, lang: str,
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
        lines.append(f"Vessel: {vessel.name or vessel.key} (vessel key {vessel.key}, MMSI {vessel.mmsi or '-'}, IMO {vessel.imo or '-'})")
        lines.append(f"Period: {label}; AIS fixes: {len(fixes)}")
        lines.append(f"First observed: {_fmt(span['first'])} at {fixes[0].lat:.5f}, {fixes[0].lon:.5f}")
        lines.append(f"Last observed: {_fmt(span['last'])} at {fixes[-1].lat:.5f}, {fixes[-1].lon:.5f}")
        lines.append(
            f"Distance along the observed track: {dist['track_km']} km over {dist['fixes_used']} fixes "
            f"(haversine; straight line between endpoints {dist['straight_km']} km)"
        )
        if dist["sparse"]:
            lines.append("The track is sparse (few fixes or long gaps): this is not a complete route.")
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
                lines.append(f"  - {v['lat']:.5f}, {v['lon']:.5f} from {_fmt(v['first_at'])} to {_fmt(v['last_at'])}")
        lines.append(
            "Coverage note: this is a capped SSB sample and AIS coverage is uneven; "
            "no position was interpolated and no cause is attributed to a gap."
        )
    else:
        lines.append(f"السفينة: {vessel.name or vessel.key} (مفتاح {vessel.key}، MMSI {vessel.mmsi or '-'}، IMO {vessel.imo or '-'})")
        lines.append(f"الفترة: {label}؛ عدد نقاط AIS: {len(fixes)}")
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
        if gaps:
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
                lines.append(f"  - {v['lat']:.5f}, {v['lon']:.5f} من {_fmt(v['first_at'])} إلى {_fmt(v['last_at'])}")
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
        imos = {v.imo for v in vessels if v.imo}
        head = (
            f"سجلات السفن المتتبعة: {len(vessels)}؛ منها {agg['vessels']} لديها نقاط AIS في العينة. "
            f"MMSI مميزة: {agg['mmsi']}؛ IMO مميزة: {len(imos)}."
            if ar
            else f"Tracked vessel records: {len(vessels)}; {agg['vessels']} of them have AIS "
            f"fixes in the sample. Distinct MMSI: {agg['mmsi']}; distinct IMO: {len(imos)}."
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
                f"توزيع نقاط AIS لكل سفينة: الأدنى {agg['per_vessel_min']}، الوسيط {agg['per_vessel_median']}، "
                f"الأعلى {agg['per_vessel_max']}؛ عدد السفن {agg['vessels']}."
            )
            if ar
            else f"Distribution of AIS fixes per vessel: min {agg['per_vessel_min']}, median "
            f"{agg['per_vessel_median']}, max {agg['per_vessel_max']}; {agg['vessels']} vessels."
        ) + "\n" + coverage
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
                f"أقدم نقطة AIS: {_fmt(agg['first'])}؛ أحدث نقطة: {_fmt(agg['last'])}."
            )
            if ar
            else f"Earliest AIS fix: {_fmt(agg['first'])}; latest: {_fmt(agg['last'])}."
        ) + "\n" + coverage
    if _ST_GAP.search(question):
        gaps = sorted(agg["max_gap_minutes"].items(), key=lambda kv: -kv[1])[:5]
        lines = [
            ("السفن ذات أكبر فجوة AIS (بالدقائق):" if ar else "Vessels with the largest AIS gaps (minutes):")
        ] + [f"- {name(k)}: {m:.0f}" for k, m in gaps]
        return "\n".join(lines) + "\n" + coverage
    if _ST_DISTINCT.search(question):
        imos = {v.imo for v in vessels if v.imo}
        return (
            (
                f"عناصر مميزة في العينة: {agg['vessels']} سفينة، {agg['mmsi']} MMSI، {len(imos)} IMO."
            )
            if ar
            else f"Distinct in the sample: {agg['vessels']} vessels, {agg['mmsi']} MMSI, {len(imos)} IMO."
        ) + "\n" + coverage
    return None


_CROSS_EVENT = re.compile(
    r"events?.{0,40}(associat|linked|related|correlat)|(associat|linked|related).{0,40}events?|"
    r"أحداث.{0,30}(مرتبط|متصلة)|(مرتبط|متصلة).{0,30}أحداث",
    re.IGNORECASE,
)
_COORD = re.compile(r"(-?\d{1,3}(?:\.\d+)?)\s*[,;]\s*(-?\d{1,3}(?:\.\d+)?)")
_COORD_CONTEXT = re.compile(r"coordinate|coordinates|lat|lon|إحداثيات|خط العرض|خط الطول", re.I)
_RADIUS = re.compile(
    r"(?:within|radius(?: of)?|inside|داخل|بنصف قطر|على بعد|ضمن)\s*(\d+(?:\.\d+)?)\s*"
    r"(km|kilomet(?:er|re)s?|كم|كيلومتر)",
    re.IGNORECASE,
)
_BBOX = re.compile(r"bounding box|bbox|rectangle|box\b|مستطيل|صندوق|منطقة محددة", re.IGNORECASE)
_NAMED_AREA = re.compile(
    r"red sea|gulf of suez|suez canal|bab[ -]el[ -]mandeb|mediterranean|egyptian eez|"
    r"البحر الأحمر|خليج السويس|قناة السويس|باب المندب|البحر المتوسط|المنطقة الاقتصادية المصرية",
    re.IGNORECASE,
)
_PROXIMITY = re.compile(
    r"near each other|proximity|close to each other|بالقرب من بعض|قرب بعضها", re.IGNORECASE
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
    question: str, lang: str, fixes: list[S.Fix], start: datetime | None, end: datetime | None,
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
        radius = float(m.group(1))
        lat, lon = pts[0]
        sel = S.within_radius(pool, lat, lon, radius)
        what = (
            f"دائرة نصف قطرها {radius} كم حول {lat}, {lon}"
            if ar
            else f"Within {radius} km of {lat}, {lon}"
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
            (
                f"من {_fmt(span['first'])} إلى {_fmt(span['last'])}؛ الفترة المطلوبة: {label}"
                if ar
                else f"{_fmt(span['first'])} to {_fmt(span['last'])}; requested period: {label}"
            )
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
    "place_cache",
    "observations/ship",
}


def _dataset_answer(groups: list[dict[str, Any]], lang: str, vessels_only: bool) -> str:
    if vessels_only:
        groups = [
            g for g in groups if g["dataset"].split("/")[0] in _VESSEL_DATASET_FAMILIES
        ]
    total = sum(g["records"] for g in groups)
    if lang == "ar":
        head = (
            "مجموعات بيانات SSB المتاحة في قاعدة المعرفة هذه"
            + (" (التي تحتوي معلومات عن السفن)" if vessels_only else "")
            + f" - محسوبة من المستندات المُدخلة، {total} سجلًا إجمالًا:"
        )
    else:
        head = (
            "SSB datasets available in this knowledge base"
            + (" that contain vessel information" if vessels_only else "")
            + f" - computed from the ingested documents, {total} records in total:"
        )
    if not groups:
        return head + ("\n- " + ("لا توجد" if lang == "ar" else "none"))
    lines = [head]
    for g in groups:
        en, ar = _DATASET_DESC.get(
            g["dataset"],
            _DATASET_DESC.get(
                g["dataset"].split("/")[0] + "/", (g["dataset"], g["dataset"])
            ),
        )
        desc = ar if lang == "ar" else en
        langs = ", ".join(sorted(g["languages"])) or "-"
        span = (
            f"{g['first'][:10]} .. {g['last'][:10]}" if g["first"] else ("غير محدد" if lang == "ar" else "no timestamp")
        )
        if lang == "ar":
            lines.append(f"- {g['dataset']} - {desc}: {g['records']} سجلًا؛ اللغات: {langs}؛ الفترة: {span}")
        else:
            lines.append(f"- {g['dataset']} - {desc}: {g['records']} records; languages: {langs}; range: {span}")
    if lang == "ar":
        lines.append(
            "ملاحظة: هذه أعداد العينة المُدخلة وليست إجمالي نظام SSB الأصلي (العينة محدودة لكل نوع). "
            "كل مجموعة مدرجة تحتوي سجلات؛ الأنواع غير المُدخلة لا تظهر في القائمة."
        )
    else:
        lines.append(
            "Note: these are counts of the ingested SSB sample, not the upstream SSB totals "
            "(the sample caps each kind). Every listed family has records; kinds that were not "
            "ingested are not listed."
        )
    return "\n".join(lines)


def compute(
    question: str, lang: str, roles: list[int], session: Session, storage: LocalStorage
) -> SsbResult | None:
    """Deterministic SSB answer for a recognised question, else ``None``."""
    if _DATASET_QUESTION.search(question):
        groups = dataset_inventory(session, roles)
        if groups:
            vessels_only = bool(_VESSEL_TOPIC.search(question))
            return SsbResult(
                _dataset_answer(groups, lang, vessels_only),
                "SELECT document_key, file_metadata FROM documents "
                "WHERE document_key LIKE 'ssb:%' AND deleted_at IS NULL",
                "SSB knowledge base",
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
            "longitude -180..180, e.g. \"within 10 km of 27.5, 33.0\"."
            if lang == "en"
            else "الإحداثيات ناقصة أو غير صحيحة: خط العرض -90..90 وخط الطول -180..180، "
            "مثل \"داخل 10 كم من 27.5, 33.0\"."
        )
        return SsbResult(msg, "coordinate validation", fx["file_name"], fx["version_id"],
                         fx["document_id"], fx["sheet"] or "")
    area = _NAMED_AREA.search(question)
    if area and not _coords(question):
        msg = (
            f"No documented boundary geometry is available for {area.group(0)}: give a "
            "bounding box or a radius around coordinates."
            if lang == "en"
            else f"لا توجد حدود موثقة لمنطقة {area.group(0)}: أعطِ مستطيلًا محددًا أو نصف قطر حول إحداثيات."
        )
        return SsbResult(msg, "geographic boundary unavailable", fx["file_name"],
                         fx["version_id"], fx["document_id"], fx["sheet"] or "")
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
                geo[0], geo[1], fx["file_name"], fx["version_id"], fx["document_id"],
                fx["sheet"] or "",
            )
    if _PROXIMITY.search(question):
        fx = tables["fixes"]
        if len(candidates) < 2:
            msg = (
                "Name two vessels (MMSI, IMO or exact name) to compare their positions in time."
                if lang == "en"
                else "اذكر سفينتين (MMSI أو IMO أو الاسم الدقيق) لمقارنة مواقعهما الزمنية."
            )
            return SsbResult(msg, "vessel-proximity", fx["file_name"], fx["version_id"],
                             fx["document_id"], fx["sheet"] or "")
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
        return SsbResult("\n".join(lines), "proximity join on fixes", fx["file_name"],
                         fx["version_id"], fx["document_id"], fx["sheet"] or "")
    if vessel is None and candidates:
        names = ", ".join(sorted({c.name or c.key for c in candidates})[:6])
        text = (
            f"Several vessels match: {names}. Say which one (MMSI, IMO or exact name)."
            if lang == "en"
            else f"عدة سفن تطابق: {names}. حدد أيها (MMSI أو IMO أو الاسم الدقيق)."
        )
        return SsbResult(text, "vessel-identity", "tracked-vessels.csv",
                         tables["vessels"]["version_id"], tables["vessels"]["document_id"], "")
    if vessel is None:
        return None
    fixes_vessel = [f for f in fixes_all if f.vessel_key == vessel.key or (vessel.mmsi and f.mmsi == vessel.mmsi)]
    start, end, label, problem = _period(question, fixes_vessel)
    if problem:
        text = (
            f"Cannot resolve the period: {problem}."
            if lang == "en"
            else f"لا يمكن تحديد الفترة: {problem}."
        )
        return SsbResult(text, "period", tables["fixes"]["file_name"],
                         tables["fixes"]["version_id"], tables["fixes"]["document_id"],
                         tables["fixes"]["sheet"] or "")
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
    if intent in ("movement", "first_last", "count", "distance", "speed", "gaps", "visited", "activity"):
        text = _history_answer(vessel, fixes, start, end, label, lang)
        if intent == "activity" and fixes:
            acts = S.activity_by_day(fixes)
            text += "\n" + (
                "Fixes per day: " if lang == "en" else "النقاط لكل يوم: "
            ) + ", ".join(f"{d}: {n}" for d, n in acts.items())
        if intent == "count":
            head = "Number of AIS fixes: " if lang == "en" else "عدد نقاط AIS: "
            text = head + str(len(fixes)) + "\n" + text
        return SsbResult(text, sql, tables["fixes"]["file_name"],
                         tables["fixes"]["version_id"], tables["fixes"]["document_id"],
                         tables["fixes"]["sheet"] or "")
    return None
