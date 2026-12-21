"""WS1C.4: semantic planner for the SSB lane.

Question -> deterministic fast path -> (only on a miss) LLM planner -> strict
validation. The LLM produces a plan of whitelisted operations; it never writes
SQL and never computes an answer. Plans are cached by normalized question shape.

Entity resolution is deliberately *not* done here: the plan carries the raw
mention and :class:`app.ssb.core.IdentityEngine` resolves it in code.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Callable

from app.ssb.core import Plan, PlanRejected, PlanStep, validate_plan

_AR_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "مايو": 5,
    "يونيو": 6, "يوليو": 7, "أغسطس": 8, "اغسطس": 8, "سبتمبر": 9, "أكتوبر": 10,
    "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}
_EN_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_CACHE: dict[str, Plan | None] = {}
_CACHE_MAX = 256

#: Schema text shown to the LLM (kept short; the validator is authoritative).
PLAN_SCHEMA_TEXT = """{
 "version": 1,
 "status": "supported | needs_clarification | unsupported",
 "reason": "short reason when not supported",
 "output_form": "answer",
 "lang": "ar | en",
 "steps": [
   {"op": "identity_lookup | identity_conflicts | mmsi_without_imo | vessel_metrics |
           gaps_threshold | longest_gap | fixes_per_period | activity_in_window |
           vessels_by_day | rank_vessels | event_counts | compare | proximity |
           category_inventory | availability | record_lookup",
    "params": {"vessel": "raw mention", "vessel_a": "...", "vessel_b": "...",
               "hours": 24, "date": "YYYY-MM-DD", "start": "ISO", "end": "ISO",
               "days": 7, "month": "YYYY-MM", "by": "fixes | events", "limit": 10,
               "record_type": "vessel_event | area_contact | military_ais_contact | ship_sighting",
               "record_id": "...", "text": "the question", "dataset": "vessels/area-sweeps.jsonl",
               "lang": "ar | en"}}
 ]
}
Never include roles, permissions, SQL or table names in params."""


def normalize(question: str) -> str:
    q = (question or "").translate(_AR_DIGITS).casefold()
    q = re.sub(r"[\u064b-\u0652\u0670\u0640]", "", q)
    for a in "أإآ":
        q = q.replace(a, "ا")
    return q.replace("ى", "ي").replace("ة", "ه")


def _has_vessel_mention(text: str) -> bool:
    """Identifier, an all-caps multi-word vessel name, or a quoted name."""
    return bool(
        re.search(r"\b\d{7,9}\b", text or "")
        or re.search(r"\b[A-Z][A-Z0-9]{1,}(?:\s+[A-Z0-9]{2,})+\b", text or "")
        or re.search(r"[\"«][^\"»]{2,}[\"»]", text or "")
    )


def _dates(text: str) -> list[date]:
    t = text.translate(_AR_DIGITS)
    out: list[date] = []
    for m in re.finditer(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", t):
        out.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", t):
        out.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
    for m in re.finditer(r"(?<!\d)(\d{1,2})\s+([A-Za-z]+|\S+)\s+(20\d{2})(?!\d)", t):
        month = _EN_MONTHS.get(m.group(2).casefold()) or _AR_MONTHS.get(m.group(2))
        if month:
            out.append(date(int(m.group(3)), month, int(m.group(1))))
    for m in re.finditer(r"\b([A-Za-z]+)\s+(\d{1,2}),?\s+(20\d{2})\b", t):
        month = _EN_MONTHS.get(m.group(1).casefold())
        if month:
            out.append(date(int(m.group(3)), month, int(m.group(2))))
    return sorted(set(out))


def _month(text: str) -> str | None:
    m = re.search(r"\b(20\d{2})-(\d{2})\b", text.translate(_AR_DIGITS))
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    for names, label in ((_EN_MONTHS, ""), (_AR_MONTHS, "")):
        for name, num in names.items():
            if re.search(r"\b" + re.escape(name) + r"\b", text, re.IGNORECASE):
                year = re.search(r"\b(20\d{2})\b", text)
                if year:
                    return f"{year.group(1)}-{num:02d}"
    return None


def _hours(text: str) -> float | None:
    t = text.translate(_AR_DIGITS)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|\bh\b|ساعة|ساعات)", t, re.IGNORECASE)
    return float(m.group(1)) if m else None


def _record(text: str) -> tuple[str, str] | None:
    m = re.search(r"vessel_event:\d+", text)
    if m:
        return "vessel_event", m.group(0)
    m = re.search(r"ship_sighting:[0-9a-f]+", text, re.IGNORECASE)
    if m:
        return "ship_sighting", m.group(0)
    m = re.search(r"area_contact:[^\s,;]+", text)
    if m:
        return "area_contact", m.group(0)
    if re.search(r"military\s+ais\s+contact|جهة اتصال AIS عسكرية", text, re.IGNORECASE) and re.search(
        r"\b\d{9}\b", text
    ):
        return "military_ais_contact", ""
    return None


def _plan(op: str, **params: Any) -> Plan:
    return validate_plan({"steps": [{"op": op, "params": {k: v for k, v in params.items() if v is not None}}]})


def plan_deterministic(question: str) -> Plan | None:
    """Clear patterns only; None means the LLM planner (or an existing handler) decides."""
    # Search both the normalized form (digits, hamza/ya/ta-marbuta unified) and the
    # original text, so an Arabic pattern written either way still matches.
    q = normalize(question) + " || " + (question or "").casefold()
    dates = _dates(question)
    record = _record(question)

    if record:
        kind, rid = record
        if kind == "military_ais_contact":
            mmsi = re.search(r"\b\d{9}\b", question)
            return _plan(
                "record_lookup",
                record_type=kind,
                record_id=f"ais_contact:{mmsi.group(0)}" if mmsi else "",
                text=question,
            )
        return _plan("record_lookup", record_type=kind, record_id=rid, text=question)

    if re.search(r"\b(conflicts?|more than one|multiple)\b.*\b(mmsi|imo|identit)", q) or re.search(
        r"(تعارض|اكثر من|أكثر من).*(mmsi|imo|هويه|هوية)", q
    ):
        return _plan("identity_conflicts")
    if re.search(r"(mmsi).*(no|without|invalid|missing).*(imo)", q) or re.search(
        r"(mmsi).*(بدون|لا يوجد|غير صالح).*(imo)", q
    ):
        return _plan("mmsi_without_imo")
    if re.search(r"area[ _-]?sweeps?|مسوحات? (ال)?مناطق|مسح (ال)?مناطق|area sweep", q):
        return _plan("availability", dataset="vessels/area-sweeps.jsonl", lang="ar" if re.search(r"[\u0600-\u06ff]", question) else "en")
    if re.search(r"records?\b.*\b(each|per|every)\b.*\b(categor|collection)", q) or re.search(
        r"(كم|عدد).*(سجل|سجلات).*(فئة|فئات|مجموعة)", q
    ):
        return _plan("category_inventory")
    if re.search(r"\b(closest|nearest)\b|أقرب", q):
        m = re.search(r"within\s+(\d+)\s*(?:min|minutes)|خلال\s+(\d+)\s*دقيقة", q)
        return _plan("proximity", delta_minutes=float(m.group(1) or m.group(2)) if m else None)
    if (
        re.search(r"\b(which|what)\b.*\bvessels?\b.*\b(most|highest|largest|top)\b.*\b(fixes|events|activity|gaps)", q)
        or re.search(r"[اأ](ي|كثر).*سفن.*(أكثر|أعلى|أكبر)", q)
    ) and not re.search(r"last\s+(seven|\d+)\s+days|آخر\s+(سبعة|\d+)\s+أيام", q):
        by = "max_gap" if re.search(r"\bgaps?\b|فجوات|فجوة", q) else ("events" if re.search(r"events?|أحداث|احداث", q) else "fixes")
        return _plan("rank_vessels", by=by, limit=10)
    if re.search(r"fixes?\b.*\b(per|each)\b.*\bday\b|daily|كل يوم|يومي", q):
        return _plan("fixes_per_period", month=_month(question))
    if re.search(r"\bgaps?\b.*(\d+(?:\.\d+)?)\s*(hours?|hrs?|ساعة)", q) and re.search(
        r"(longer|over|more than|greater|exceed|>|تزيد|أكثر|أطول من)", q
    ):
        return _plan("gaps_threshold", hours=_hours(question))
    if re.search(r"longest\b.*\bgap|أطول.*(فجوة|انقطاع)", q):
        return _plan("longest_gap", vessel=question)
    if re.search(r"\bcompare\b|قارن", q):
        return _plan("compare", vessel_a=question, vessel_b=question)
    if dates or re.search(r"last\s+(seven|\d+)\s+days|آخر\s+(سبعة|\d+)\s+أيام", q):
        days = 7
        m = re.search(r"last\s+(\d+)\s+days", q) or re.search(r"آخر\s+(\d+)\s+أيام", q)
        if m:
            days = int(m.group(1))
        if re.search(r"\bvessels?\b|سفن|السفن", q) and re.search(r"(transmitted|active|أرسلت|نشطة)", q) and len(dates) == 1:
            return _plan("vessels_by_day", date=dates[0].isoformat())
        if re.search(r"\b(activity|fixes|active|نشاط|تثبيتات)\b", q):
            return _plan(
                "activity_in_window",
                start=dates[0].isoformat() if len(dates) >= 2 else None,
                end=dates[-1].isoformat() if len(dates) >= 2 else None,
                days=days if len(dates) < 2 else None,
            )
    if re.search(r"\bevents?\b|أحداث|احداث|حدث", q) and re.search(r"how many|count|عدد|كم", q):
        return _plan("event_counts", vessel=question if _has_vessel_mention(question) else None)
    if re.search(r"\b(mmsi|imo)\b", q) and re.search(r"\b(what|which|ما|أي)\b", q):
        return _plan("identity_lookup", vessel=question)
    if re.search(r"\b(fixes|first|last|speed|track|distance|days|gaps?)\b|تثبيت|نقاط|موقع|مواقع|أحدث|احدث|أقدم|سرعة|مسافة|فجوة|فجوات|أيام|ايام", q) and (
        re.search(r"vessel|ship|سفينة", q) or _has_vessel_mention(question)
    ):
        return _plan("vessel_metrics", vessel=question)
    return None


def plan_with_llm(
    question: str,
    call: Callable[[str], str],
    *,
    lang: str = "en",
    use_cache: bool = True,
) -> Plan | None:
    """LLM planner with strict validation, one repair attempt and a plan cache.

    ``call`` takes the user prompt and returns the model's text. Timeouts and
    transport errors are the caller's responsibility (the LLM client enforces a
    hard timeout); this function never raises on bad model output.
    """
    key = normalize(question)
    if use_cache and key in _CACHE:
        return _CACHE[key]
    plan: Plan | None = None
    error = ""
    for _attempt in range(2):
        prompt = question + (
            f"\nThe previous plan was rejected: {error}. Correct it." if error else ""
        )
        text = call(prompt)
        if not text:
            break
        m = re.search(r"\{.*\}", text, re.S)
        try:
            raw = json.loads(m.group(0)) if m else {}
            plan = validate_plan(raw)
            if plan.status != "supported" or plan.steps:
                break
            error = "a supported plan needs at least one step"
        except (json.JSONDecodeError, PlanRejected, ValueError) as exc:
            error = str(exc)[:200]
            plan = None
    if plan is not None and plan.lang == "":
        plan.lang = lang
    if use_cache:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = plan
    return plan


def cache_info() -> dict[str, Any]:
    return {"size": len(_CACHE), "max": _CACHE_MAX}
