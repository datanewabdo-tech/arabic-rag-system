from pathlib import Path

p = Path("backend/app/ssb/query.py")
s = p.read_text(encoding="utf-8")

old = """    if _PROXIMITY.search(question):
        fx = tables["fixes"]
        if len(candidates) < 2:
            msg = (
                \"Name two vessels (MMSI, IMO or exact name) to compare their positions in time.\"
                if lang == \"en\"
                else \"اذكر سفينتين (MMSI أو IMO أو الاسم الدقيق) لمقارنة مواقعهما الزمنية.\"
            )
            return SsbResult(
                msg,
                \"vessel-proximity\",
                fx[\"file_name\"],
                fx[\"version_id\"],
                fx[\"document_id\"],
                fx[\"sheet\"] or \"\",
            )"""
if old not in s:
    print("MISS")
    raise SystemExit(1)

new = r"""    # Cross-dataset association questions (ship sightings <-> tracked vessels / events).
    _ASSOC_Q = re.compile(r"\b(associat|link|match|confirm|same vessel|possible)\b|ارتباط|مطابق|تأكيد|نفس السفينة|محتمل|مرتبطة|تطابق", re.I)
    _SIGHTING_Q = re.compile(r"\b(sighting|sightings|ship[- ]sighting)\b|مشاهدة|مشاهدات|رصد بحري", re.I)
    _NAME_ONLY = re.compile(r"\bonly\b.*\bname|name[- ]only|بالاسم فقط|فقط.*الاسم|مجرد الاسم", re.I)
    _EXACT_MMSI = re.compile(r"\bexact\b.*\bmmsi\b|\bmmsi\b.*\bexact\b|MMSI.*مؤكد|مطابقة.*MMSI|بالـ?\s*MMSI", re.I)
    _EXACT_IMO = re.compile(r"\bexact\b.*\bimo\b|\bimo\b.*\bexact\b|IMO.*مؤكد|مطابقة.*IMO|بالـ?\s*IMO", re.I)

    if _ASSOC_Q.search(question) and (_SIGHTING_Q.search(question) or re.search(r"\bvessel names?\b|اسماء? السفن|أسماء السفن|أسماء", question, re.I)):
        sightings_rows = (tables.get("sightings") or {}).get("rows") or []
        vessels_all = _vessels(tables)
        fixes_all_local = S.parse_fixes((tables.get("fixes") or {}).get("rows") or []) if "fixes" in tables else []
        by_mmsi: dict[str, list[S.Vessel]] = {}
        by_imo: dict[str, list[S.Vessel]] = {}
        by_name: dict[str, list[S.Vessel]] = {}
        for v in vessels_all:
            if v.mmsi:
                by_mmsi.setdefault(v.mmsi, []).append(v)
            if v.imo:
                by_imo.setdefault(v.imo, []).append(v)
            if v.name:
                by_name.setdefault(v.name.strip().lower(), []).append(v)

        confirmed_mmsi = []
        confirmed_imo = []
        name_only = []
        for r in sightings_rows:
            ship = str(r.get("ship") or r.get("name") or "").strip()
            if not ship:
                continue
            rec = {
                "sighting_id": r.get("id"),
                "ship": ship,
                "place": r.get("place"),
                "at": r.get("seen_at") or r.get("collected_at") or r.get("posted_at"),
                "mmsi": str(r["mmsi"]) if r.get("mmsi") not in (None, "", "None") else None,
                "imo": str(r["imo"]) if r.get("imo") not in (None, "", "None") else None,
            }
            mmsi = rec["mmsi"]
            imo = rec["imo"]
            matched = False
            if mmsi and mmsi in by_mmsi:
                for v in by_mmsi[mmsi]:
                    confirmed_mmsi.append({**rec, "matched_vessel": v.name, "matched_key": v.key, "method": "exact_mmsi", "confidence": "confirmed"})
                matched = True
            if imo and imo in by_imo:
                for v in by_imo[imo]:
                    confirmed_imo.append({**rec, "matched_vessel": v.name, "matched_key": v.key, "method": "exact_imo", "confidence": "confirmed"})
                matched = True
            key = ship.lower()
            if not matched and key in by_name:
                for v in by_name[key]:
                    at = S.parse_time(rec["at"])
                    fixes_v = [f for f in fixes_all_local if f.vessel_key == v.key or (v.mmsi and f.mmsi == v.mmsi)]
                    near = len([f for f in fixes_v if at and abs((f.at - at).total_seconds()) <= 6*3600]) if at else 0
                    name_only.append({
                        **rec, "matched_vessel": v.name, "matched_key": v.key, "matched_mmsi": v.mmsi, "matched_imo": v.imo,
                        "method": "name_exact_string", "confidence": "possible_lead",
                        "fixes_within_6h": near,
                        "note": "name match only; never identity without exact identifier",
                    })
        ar = lang == "ar"
        lines = []
        show_confirmed_mmsi = (not _NAME_ONLY.search(question) and not _EXACT_IMO.search(question)) or _EXACT_MMSI.search(question) or (not _NAME_ONLY.search(question) and not _EXACT_IMO.search(question) and not _EXACT_MMSI.search(question))
        show_confirmed_imo = (not _NAME_ONLY.search(question) and not _EXACT_MMSI.search(question)) or _EXACT_IMO.search(question) or (not _NAME_ONLY.search(question) and not _EXACT_IMO.search(question) and not _EXACT_MMSI.search(question))
        show_name = (not _EXACT_MMSI.search(question) and not _EXACT_IMO.search(question)) or _NAME_ONLY.search(question) or (not _NAME_ONLY.search(question) and not _EXACT_IMO.search(question) and not _EXACT_MMSI.search(question))
        if show_confirmed_mmsi:
            lines.append((f"مطابقات مؤكدة (MMSI مطابق تمامًا): {len(confirmed_mmsi)}" if ar else f"Confirmed associations (exact MMSI match): {len(confirmed_mmsi)}"))
            for a in confirmed_mmsi[:10]:
                lines.append(f"- sighting {a['sighting_id']} {a['ship']} @ {a['place']} ({a['at']}) -> {a['matched_vessel']} ({a['matched_key']}), method={a['method']}, confidence={a['confidence']}")
        if show_confirmed_imo:
            lines.append((f"مطابقات مؤكدة (IMO مطابق تمامًا): {len(confirmed_imo)}" if ar else f"Confirmed associations (exact IMO match): {len(confirmed_imo)}"))
            for a in confirmed_imo[:10]:
                lines.append(f"- sighting {a['sighting_id']} {a['ship']} @ {a['place']} ({a['at']}) -> {a['matched_vessel']} ({a['matched_key']}), method={a['method']}, confidence={a['confidence']}")
        if show_name:
            lines.append((f"ارتباطات محتملة بالاسم فقط (ليست هوية): {len(name_only)}" if ar else f"Possible name-based associations (NOT identity): {len(name_only)}"))
            for a in name_only[:15]:
                lines.append(f"- sighting {a['sighting_id']} {a['ship']} @ {a['place']} ({a['at']}) -> {a['matched_vessel']} (key {a['matched_key']}, MMSI {a.get('matched_mmsi')}, IMO {a.get('matched_imo')}), fixes within +/-6h={a['fixes_within_6h']}, method={a['method']}, confidence={a['confidence']}")
            lines.append(("ملاحظة: تطابق الاسم مؤشر للمراجعة اليدوية فقط ولا يثبت هوية السفينة. ولا يجوز افتراض أن سفينتين متشابهتي الاسم هما نفس السفينة." if ar else "Note: a name match is a lead for manual review only; it does not prove vessel identity. Two similarly named vessels must not be assumed to be the same vessel."))
        prov = tables.get("sightings") or tables.get("vessels") or tables.get("fixes") or {}
        return SsbResult("\n".join(lines), "cross-dataset association: sightings(name/mmsi/imo) vs tracked-vessels", prov.get("file_name","ship-sightings.csv"), prov.get("version_id",""), prov.get("document_id",""), prov.get("sheet") or "")

    if _PROXIMITY.search(question):
        fx = tables["fixes"]
        if len(candidates) < 2:
            msg = (
                "Name two vessels (MMSI, IMO or exact name) to compare their positions in time."
                if lang == "en"
                else "اذكر سفينتين (MMSI أو IMO أو الاسم الدقيق) لمقارنة مواقعهما الزمنية."
            )
            return SsbResult(
                msg,
                "vessel-proximity",
                fx["file_name"],
                fx["version_id"],
                fx["document_id"],
                fx["sheet"] or "",
            )"""
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("ok")
