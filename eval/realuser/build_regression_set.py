"""WS1B: build the real-user regression set from the transcript cases.

The raw transcript file is not present in the repository, so the cases are the
19 listed in the work order plus independently written variants (paraphrases,
typos, mixed language, vague and follow-up forms). Expected values are computed
from DuckDB here, never from application output.

    python eval/realuser/build_regression_set.py
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any

import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from eval.ssb.question_bank.validate_question_bank import Sources, haversine  # noqa: E402

OUT = Path(__file__).resolve().parent / "regression_transcript.jsonl"


def closest_pairs(src: Sources, delta_minutes: int = 30) -> list[tuple[str, str, float, str]]:
    """Closest recorded fix pairs within the time tolerance (no interpolation)."""
    fixes = src.fixes
    best: dict[tuple[str, str], tuple[float, str]] = {}
    j = 0
    for i, a in enumerate(fixes):
        if j < i:
            j = i
        while j < len(fixes) and (fixes[j]["_at"] - a["_at"]).total_seconds() <= delta_minutes * 60:
            b = fixes[j]
            j += 1
            if a.get("vessel_key") == b.get("vessel_key"):
                continue
            km = haversine((float(a["lat"]), float(a["lon"])), (float(b["lat"]), float(b["lon"])))
            key = tuple(sorted((str(a.get("vessel_key")), str(b.get("vessel_key")))))
            if key not in best or km < best[key][0]:
                best[key] = (km, a["_at"].isoformat())
    ranked = sorted(((k[0], k[1], v[0], v[1]) for k, v in best.items()), key=lambda x: x[2])
    return ranked[:5]


def vessel_multi_mmsi(src: Sources) -> list[dict[str, Any]]:
    by_name: dict[str, set[str]] = defaultdict(set)
    for r in src.tracked:
        if r.get("name") and r.get("mmsi") is not None:
            by_name[str(r["name"])].add(str(int(r["mmsi"])))
    return [{"name": n, "mmsi": sorted(v)} for n, v in by_name.items() if len(v) > 1]


def valid_imo(value: Any) -> bool:
    """7 digits with the IMO check digit (not just a 7-digit number)."""
    if value in (None, ""):
        return False
    text = str(int(value)) if isinstance(value, (int, float)) else str(value).strip()
    if not (text.isdigit() and len(text) == 7):
        return False
    total = sum(int(d) * factor for d, factor in zip(text[:6], (7, 6, 5, 4, 3, 2), strict=True))
    return total % 10 == int(text[6])


def identity_rows(src: Sources) -> list[tuple[str | None, str | None, str | None]]:
    """(name, mmsi, imo) from every identity-bearing table, deduplicated."""
    rows: list[tuple[str | None, str | None, str | None]] = []
    for table, name_col in (
        ("tracked", "name"),
        ("area_contacts", "name"),
        ("ais_contacts", "name"),
        ("sightings", "ship"),
    ):
        for r in src.tables[table]:
            mmsi = str(int(r["mmsi"])) if r.get("mmsi") is not None else None
            imo = str(int(r["imo"])) if r.get("imo") is not None else None
            rows.append((r.get(name_col), mmsi, imo))
    return list(dict.fromkeys(rows))


def identity_conflicts(src: Sources) -> dict[str, list[Any]]:
    """Same identity with disagreeing identifiers (kept as conflicts, never merged)."""
    by_imo: dict[str, set[str]] = defaultdict(set)
    by_mmsi: dict[str, set[str]] = defaultdict(set)
    by_name: dict[str, set[str]] = defaultdict(set)
    for name, mmsi, imo in identity_rows(src):
        if mmsi and imo:
            by_imo[imo].add(mmsi)
            by_mmsi[mmsi].add(imo)
        if name and mmsi:
            by_name[str(name)].add(mmsi)
    return {
        "imo_with_multiple_mmsi": {k: sorted(v) for k, v in by_imo.items() if len(v) > 1},
        "mmsi_with_multiple_imo": {k: sorted(v) for k, v in by_mmsi.items() if len(v) > 1},
        "name_with_multiple_mmsi": {k: sorted(v) for k, v in by_name.items() if len(v) > 1},
    }


def mmsi_without_imo(src: Sources) -> list[dict[str, Any]]:
    """Distinct MMSI values seen anywhere with no valid IMO (check digit included)."""
    out: dict[str, dict[str, Any]] = {}
    for name, mmsi, imo in identity_rows(src):
        if mmsi and not valid_imo(imo):
            out.setdefault(mmsi, {"name": name, "mmsi": mmsi, "imo": imo})
    return list(out.values())


def per_vessel_events(src: Sources) -> list[tuple[str, int]]:
    c: Counter[str] = Counter()
    for r in src.events:
        c[str(r.get("vessel_key"))] += 1
    return c.most_common(10)


def daily_counts(src: Sources, month: str) -> list[tuple[str, int]]:
    c: Counter[str] = Counter(r["_at"].date().isoformat() for r in src.fixes if r["_at"].date().isoformat().startswith(month))
    return sorted(c.items())


def main() -> int:
    src = Sources()
    anchor = src.fixes[-1]["_at"]
    week_start = anchor - timedelta(days=7)
    msc = src.vessel_metrics("636018325")
    sea = src.vessel_metrics("311000246")
    window_start = src.fixes[-1]["_at"].replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    dec_fixes = [r for r in src.fixes if r["_at"].month == 12]
    dec_start = min(r["_at"] for r in dec_fixes) if dec_fixes else window_start
    dec_end = max(r["_at"] for r in dec_fixes) if dec_fixes else anchor
    categories = {
        "fixes": len(src.fixes),
        "vessel-events": len(src.events),
        "tracked-vessels": len(src.tracked),
        "ship-sightings": len(src.tables["sightings"]),
        "ais-contacts": len(src.tables["ais_contacts"]),
        "area-contacts": len(src.tables["area_contacts"]),
        "screening-state": len(src.tables["screening"]),
        "map-events": len(src.tables["map_events"]),
    }
    msc_contacts = [
        r for r in src.tables["area_contacts"] + src.tables["ais_contacts"]
        if str(r.get("mmsi")) == "636018325"
    ]
    multi = vessel_multi_mmsi(src)
    conflicts = identity_conflicts(src)
    no_imo = mmsi_without_imo(src)
    gaps24 = [
        (v, m["max_gap_h"])
        for v in sorted(src.by_mmsi)
        for m in [src.vessel_metrics(v)]
        if m["max_gap_h"] > 24
    ]

    facts = {
        "closest": closest_pairs(src),
        "msc_fix_count": msc["fix_count"],
        "msc_max_gap": round(msc["max_gap_h"], 2),
        "msc_gaps6": msc["gaps_gt6"],
        "msc_gaps24": msc["gaps_gt24"],
        "sea_fix_count": sea["fix_count"],
        "multi_mmsi": multi,
        "conflicts": conflicts,
        "conflict_count": sum(len(v) for v in conflicts.values()),
        "no_imo_count": len(no_imo),
        "no_imo": no_imo[:5],
        "event_ranking": per_vessel_events(src),
        "dec_fixes": len(dec_fixes),
        "dec_range": [dec_start.isoformat(), dec_end.isoformat()],
        "daily_dec": daily_counts(src, "2026-12"),
        "week_counts": Counter(str(r.get("vessel_key")) for r in src.fixes if week_start <= r["_at"] <= anchor).most_common(5),
        "anchor": anchor.isoformat(),
        "week_start": week_start.isoformat(),
        "categories": categories,
        "msc_contacts": len(msc_contacts),
        "msc_contact_ids": [str(r.get("id")) for r in msc_contacts[:5]],
        "vessels_on_1210": sorted({str(r.get("vessel_key")) for r in src.fixes if r["_at"].date().isoformat() == "2026-12-10"}),
        "gaps24_count": len(gaps24),
        "gaps24": gaps24[:5],
        "multi_count": len(multi),
        "vessel_counts": {
            "unique_mmsi_fixes": len(src.by_mmsi),
            "tracked_records": len(src.tracked),
            "names": len({r.get("name") for r in src.tracked if r.get("name")}),
        },
        "area_sweeps": "area_sweeps not ingested (0 of 75 in sample)",
    }

    cases: list[dict[str, Any]] = []

    def add(case: int, lang: str, question: str, expected: str, nums: list[str], anyof: list[list[str]], *, not_found: bool = False, kind: str = "base") -> None:
        cases.append(
            {
                "id": f"tr{case:02d}_{kind}_{lang}",
                "case": case,
                "lang": lang,
                "question": question,
                "expected": expected,
                "must_numbers": nums,
                "must_contain_any": anyof,
                "expect_not_found": not_found,
                "source_files": [],
            }
        )

    # 1 closest vessels
    c1 = facts["closest"][0]
    add(1, "en", "Which vessels were closest to each other in the available AIS data?", f"closest pair {c1[0]} / {c1[1]} at {c1[2]:.3f} km", [f"{c1[2]:.1f}"], [["closest", "nearest", "أقرب"]])
    add(1, "ar", "أي السفن كانت الأقرب إلى بعضها في بيانات AIS المتاحة؟", f"closest pair {c1[0]} / {c1[1]} at {c1[2]:.3f} km", [f"{c1[2]:.1f}"], [["أقرب", "closest", "nearest"]])
    # 2 records associated with MSC LEA II
    total_msc = msc["fix_count"] + sum(1 for r in src.events if str(r.get("vessel_key")).endswith("636018325")) + len(msc_contacts)
    add(2, "en", "Find all records associated with MSC LEA II.", f"fixes {msc['fix_count']}, contacts {len(msc_contacts)}, total at least {total_msc}", [str(msc["fix_count"])], [["MSC LEA II"]])
    add(2, "ar", "ابحث عن جميع السجلات المرتبطة بالسفينة MSC LEA II.", f"fixes {msc['fix_count']}, contacts {len(msc_contacts)}", [str(msc["fix_count"])], [["MSC LEA II"]])
    # 3 MMSI and IMO
    add(3, "en", "What MMSI and IMO numbers are associated with MSC LEA II?", "MMSI 636018325, IMO 9162643", ["636018325", "9162643"], [["MMSI"], ["IMO"]])
    add(3, "ar", "ما أرقام MMSI و IMO المرتبطة بالسفينة MSC LEA II؟", "MMSI 636018325, IMO 9162643", ["636018325", "9162643"], [["MMSI"], ["IMO"]])
    # 4 MMSI without valid IMO
    add(4, "en", "List all vessels that have an MMSI but no valid IMO number.", f"{facts['no_imo_count']} vessels; e.g. {', '.join(str(x['mmsi']) for x in facts['no_imo'])}", [str(facts["no_imo_count"])], [["MMSI"], ["IMO"]])
    add(4, "ar", "اعرض جميع السفن التي لديها MMSI ولكن بدون رقم IMO صالح.", f"{facts['no_imo_count']} vessels", [str(facts["no_imo_count"])], [["MMSI"], ["IMO"]])
    # 5 more than one MMSI / identity conflicts
    add(5, "en", "Are there vessels associated with more than one MMSI?", f"{facts['conflict_count']} conflict entries: {facts['conflicts']}", [str(facts["conflict_count"])], [["conflict", "تعارض", "multiple", "أكثر من"]])
    add(5, "ar", "هل توجد سفن مرتبطة بأكثر من رقم MMSI؟", f"{facts['conflict_count']} conflict entries", [str(facts["conflict_count"])], [["تعارض", "أكثر من", "conflict"]])
    # 6 gaps > 6h for MSC LEA II
    add(6, "en", "Identify all AIS transmission gaps longer than six hours for MSC LEA II.", f"{msc['gaps_gt6']} gaps over 6 h", [str(msc["gaps_gt6"])], [["gap", "فجوة"]])
    add(6, "ar", "حدد جميع فجوات إرسال AIS التي تزيد عن ست ساعات للسفينة MSC LEA II.", f"{msc['gaps_gt6']} gaps over 6 h", [str(msc["gaps_gt6"])], [["فجوة", "gap"]])
    # 7 longest gap
    add(7, "en", "What was the longest AIS gap recorded for MSC LEA II?", f"{facts['msc_max_gap']} h", [f"{facts['msc_max_gap']:.0f}"], [["233", "hour", "ساعة"]])
    add(7, "ar", "ما أطول فجوة AIS مسجلة للسفينة MSC LEA II؟", f"{facts['msc_max_gap']} h", [f"{facts['msc_max_gap']:.0f}"], [["ساعة", "hour"]])
    # 8 vessels with gaps > 24h
    add(8, "en", "Which vessels experienced AIS gaps longer than 24 hours?", f"{facts['gaps24_count']} vessels, e.g. {facts['gaps24'][:3]}", [str(facts["gaps24_count"])], [["24"]])
    add(8, "ar", "أي السفن تعرضت لفجوات AIS أطول من 24 ساعة؟", f"{facts['gaps24_count']} vessels", [str(facts["gaps24_count"])], [["24"]])
    # 9 highest event count per vessel
    top_v, top_n = facts["event_ranking"][0]
    add(9, "en", "Which vessels have the highest number of recorded events?", f"per vessel: {facts['event_ranking'][:3]}", [str(top_n)], [["vessel", "سفينة"]])
    add(9, "ar", "أي السفن لديها أعلى عدد من الأحداث المسجلة؟", f"per vessel: {facts['event_ranking'][:3]}", [str(top_n)], [["سفينة", "vessel"]])
    # 10 activity in window
    add(10, "en", "What AIS activity was recorded between 1 December 2026 and 15 December 2026?", f"{facts['dec_fixes']} fixes, range {facts['dec_range']}", [str(facts["dec_fixes"])], [["fix", "تثبيت"]])
    add(10, "ar", "ما نشاط AIS المسجل بين 1 ديسمبر 2026 و15 ديسمبر 2026؟", f"{facts['dec_fixes']} fixes", [str(facts["dec_fixes"])], [["تثبيت", "fix"]])
    # 11 vessels on a date
    add(11, "en", "List all vessels that transmitted AIS on 10 December 2026.", f"{len(facts['vessels_on_1210'])} vessels", [str(len(facts["vessels_on_1210"]))], [["vessel", "سفينة"]])
    add(11, "ar", "اعرض جميع السفن التي أرسلت AIS في 10 ديسمبر 2026.", f"{len(facts['vessels_on_1210'])} vessels", [str(len(facts["vessels_on_1210"]))], [["سفينة", "vessel"]])
    # 12 fixes per day
    add(12, "en", "How many AIS fixes were recorded each day during December 2026?", f"{len(facts['daily_dec'])} days: {facts['daily_dec'][:3]}", [str(facts["daily_dec"][0][1])], [["day", "يوم"]])
    add(12, "ar", "كم عدد تثبيتات AIS المسجلة كل يوم خلال ديسمبر 2026؟", f"{len(facts['daily_dec'])} days", [str(facts["daily_dec"][0][1])], [["يوم", "day"]])
    # 13 last seven days of the dataset
    add(13, "en", "Which vessels had the most activity during the last seven days of the dataset?", f"window {facts['week_start']}..{facts['anchor']}; top {facts['week_counts'][:3]}", [str(facts["week_counts"][0][1])], [["2026-12-08", "seven", "سبعة"]])
    add(13, "ar", "أي السفن كانت الأكثر نشاطًا خلال الأيام السبعة الأخيرة من مجموعة البيانات؟", f"window {facts['week_start']}..{facts['anchor']}", [str(facts["week_counts"][0][1])], [["2026-12-08", "سبعة", "seven"]])
    # 14 comparison
    add(14, "en", "Compare MSC LEA II and SEAPEAK CREOLE by AIS activity, number of fixes and reporting gaps.", f"MSC {msc['fix_count']} fixes / {msc['gaps_gt6']} gaps>6h; SEAPEAK {sea['fix_count']} / {sea['gaps_gt6']}", [str(msc["fix_count"]), str(sea["fix_count"])], [["MSC LEA II"], ["SEAPEAK CREOLE"]])
    add(14, "ar", "قارن بين MSC LEA II و SEAPEAK CREOLE من حيث نشاط AIS وعدد التثبيتات وفجوات الإبلاغ.", f"MSC {msc['fix_count']}; SEAPEAK {sea['fix_count']}", [str(msc["fix_count"]), str(sea["fix_count"])], [["MSC LEA II"], ["SEAPEAK CREOLE"]])
    # 15 records per category
    add(15, "en", "How many records are available in each SSB data category?", f"{categories}", [str(categories["fixes"]), str(categories["vessel-events"])], [["fixes"], ["vessel-events"]])
    add(15, "ar", "كم عدد السجلات المتاحة في كل فئة من فئات بيانات SSB؟", f"{categories}", [str(categories["fixes"])], [["fixes", "التثبيتات"]])
    # 16 area sweeps
    add(16, "en", "Are area sweep records available in the current dataset?", "not ingested (area_sweeps 0 of 75 in sample)", [], [["not ingested", "غير مُدرجة", "not available"]], not_found=False)
    add(16, "ar", "هل سجلات مسح المناطق متاحة في مجموعة البيانات الحالية؟", "not ingested", [], [["غير مُدرجة", "not ingested", "غير متاحة"]])
    # 17 AIS contacts associated with MSC LEA II
    add(17, "en", "Show all AIS contacts associated with MSC LEA II.", f"{len(msc_contacts)} contacts: {facts['msc_contact_ids']}", [str(len(msc_contacts))], [["MSC LEA II"]])
    add(17, "ar", "اعرض جميع جهات اتصال AIS المرتبطة بالسفينة MSC LEA II.", f"{len(msc_contacts)} contacts", [str(len(msc_contacts))], [["MSC LEA II"]])
    # 18 vessel counts with definitions
    add(18, "en", "How many vessels are currently represented in the SSB dataset?", f"unique MMSI in fixes {facts['vessel_counts']['unique_mmsi_fixes']}; tracked records {facts['vessel_counts']['tracked_records']}; distinct names {facts['vessel_counts']['names']}", [str(facts["vessel_counts"]["unique_mmsi_fixes"]), str(facts["vessel_counts"]["tracked_records"])], [["MMSI"], ["tracked", "متتبعة"]])
    add(18, "ar", "كم عدد السفن الممثلة حاليًا في مجموعة بيانات SSB؟", f"MMSI {facts['vessel_counts']['unique_mmsi_fixes']}; tracked {facts['vessel_counts']['tracked_records']}", [str(facts["vessel_counts"]["unique_mmsi_fixes"]), str(facts["vessel_counts"]["tracked_records"])], [["MMSI"], ["متتبعة", "tracked"]])
    # 19 Arabic control (case 2)
    add(19, "ar", "ابحث عن جميع السجلات المرتبطة بالسفينة MSC LEA II.", f"fixes {msc['fix_count']}", [str(msc["fix_count"])], [["MSC LEA II"]])

    # ---- variants: paraphrases, typos, mixed language, vague, follow-up
    variants = [
        (2, "en", "Show me every record that belongs to MSC LEA II."),
        (2, "ar", "اعطني كل السجلات الخاصة بسفينة MSC LEA II"),
        (2, "mixed", "Find كل السجلات associated with MSC LEA II"),
        (2, "en", "MSC LEA II records?"),
        (3, "en", "MMSI and IMO for MSC LEA II?"),
        (3, "ar", "ما هو MMSI و IMO لسفينة MSC LEA II؟"),
        (3, "mixed", "MSC LEA II - MMSI? IMO?"),
        (4, "en", "which vessels have mmsi but no valid imo"),
        (4, "ar", "السفن ذات MMSI بدون IMO صالح"),
        (4, "mixed", "vessels with MMSI but no IMO"),
        (5, "en", "Any vessel with multiple MMSI numbers?"),
        (5, "ar", "هل هناك سفينة لها أكثر من MMSI؟"),
        (6, "en", "List AIS gaps over 6 hours for MSC LEA II."),
        (6, "ar", "فجوات AIS الأطول من 6 ساعات للسفينة MSC LEA II"),
        (6, "mixed", "MSC LEA II gaps > 6h?"),
        (7, "en", "longest AIS gap MSC LEA II"),
        (7, "ar", "أطول انقطاع في رصد AIS للسفينة MSC LEA II"),
        (8, "en", "vessels with gaps over a day"),
        (8, "ar", "السفن التي لديها فجوات أكثر من يوم"),
        (8, "mixed", "gaps > 24 hours which vessels?"),
        (9, "en", "top vessels by event count"),
        (9, "ar", "أكثر السفن أحداثًا"),
        (10, "en", "AIS activity 2026-12-01 to 2026-12-15"),
        (10, "ar", "نشاط AIS من 1 إلى 15 ديسمبر 2026"),
        (11, "en", "which vessels transmitted on 2026-12-10"),
        (11, "ar", "السفن التي أرسلت في 10-12-2026"),
        (12, "en", "daily fix counts December 2026"),
        (12, "ar", "عدد التثبيتات يوميًا في ديسمبر 2026"),
        (13, "en", "most active vessels in the last 7 days of data"),
        (13, "ar", "أنشط السفن في آخر سبعة أيام من البيانات"),
        (14, "en", "MSC LEA II vs SEAPEAK CREOLE: fixes, gaps, activity"),
        (14, "ar", "مقارنة MSC LEA II و SEAPEAK CREOLE"),
        (15, "en", "record counts per SSB category"),
        (15, "ar", "عدد السجلات في كل فئة SSB"),
        (16, "en", "do we have area sweeps?"),
        (16, "ar", "هل توجد مسوحات مناطق؟"),
        (17, "en", "AIS contacts for MSC LEA II"),
        (17, "ar", "جهات اتصال AIS للسفينة MSC LEA II"),
        (18, "en", "how many vessels in the dataset?"),
        (18, "ar", "كم سفينة في مجموعة البيانات؟"),
        (1, "en", "closest vessels to each other"),
        (1, "ar", "أقرب سفينتين إلى بعضهما"),
        (19, "en", "records for MSC LEA II (Arabic control asked in English)"),
        (19, "ar", "سجلات MSC LEA II"),
    ]
    base_by_case = defaultdict(dict)
    for c in cases:
        base_by_case[c["case"]][c["lang"]] = c
    for n, (case, lang, question) in enumerate(variants, 1):
        base = base_by_case[case].get("en") or base_by_case[case].get("ar")
        if base is None:
            continue
        add(
            case,
            "en" if lang == "mixed" else lang,
            question,
            base["expected"],
            base["must_numbers"],
            base["must_contain_any"],
            not_found=base["expect_not_found"],
            kind=f"var{n:02d}",
        )
        cases[-1]["variant_style"] = lang

    OUT.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8")
    print(json.dumps({"records": len(cases), "by_case": dict(Counter(c["case"] for c in cases)), "by_lang": dict(Counter(c["lang"] for c in cases)), "out": str(OUT)}, ensure_ascii=False, indent=1))
    print(
        json.dumps(
            {
                "closest": facts["closest"][:1],
                "conflict_count": facts["conflict_count"],
                "imo_conflicts": len(facts["conflicts"]["imo_with_multiple_mmsi"]),
                "name_conflicts": len(facts["conflicts"]["name_with_multiple_mmsi"]),
                "no_imo_count": facts["no_imo_count"],
                "multi_mmsi": len(facts["multi_mmsi"]),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
