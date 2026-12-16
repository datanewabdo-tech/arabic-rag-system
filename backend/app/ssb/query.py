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
    ("movement", r"movement|history|track|route|حركة|سجل|تتبع|مسار"),
    ("first_last", r"first.*last|last.*first|أول|آخر|اول"),
    ("count", r"how many.{0,25}fix|number of fix|fix(es)? count|كم عدد|عدد النقاط"),
    ("distance", r"distance|مسافة"),
    ("speed", r"speed|السرعة"),
    ("gaps", r"\bgap|gaps|انقطاع|فجوة"),
    ("visited", r"visit|location|زار|المواقع"),
    ("nearby", r"nearby|proximity|قريب|بالقرب"),
    ("activity", r"activity|per day|by day|النشاط|يومي"),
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
    return None, []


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
            lines.append(f"Distinct stay areas (1 km): {len(visits)}")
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
            lines.append(f"مناطق البقاء المتميزة (1 كم): {len(visits)}")
            for v in visits[:8]:
                lines.append(f"  - {v['lat']:.5f}, {v['lon']:.5f} من {_fmt(v['first_at'])} إلى {_fmt(v['last_at'])}")
        lines.append(
            "ملاحظة التغطية: هذه عينة SSB محدودة وتغطية AIS غير متساوية؛ لم يُستنتج أي موقع ولم تُنسب أي فجوة إلى سبب."
        )
    return "\n".join(lines)


def compute(
    question: str, lang: str, roles: list[int], session: Session, storage: LocalStorage
) -> SsbResult | None:
    """Deterministic SSB answer for a recognised question, else ``None``."""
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
