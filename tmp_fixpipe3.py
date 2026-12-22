from pathlib import Path
p = Path("backend/app/generation/pipeline.py")
s = p.read_text(encoding="utf-8")
old = """    #: Cheap pre-filter: only vessel/AIS questions can use the SSB structured layer.
    _SSB_QUESTION = re.compile(
        r\"\\b(vessels?|ships?|mmsi|imo|ais|fix(es)?|tracks?|hull|ssb|datasets?)\\b|\"
        r\"(near each other|proximity|associated with|linked to|within \\d+\\s*km|bounding box)|\"
        r\"(سفينة|السفينة|السفن|تتبع|إحداثيات|مجموعات البيانات|بيانات SSB|بالقرب من بعض)\",
        re.IGNORECASE,
    )"""
new = r"""    #: Cheap pre-filter: only vessel/AIS questions can use the SSB structured layer.
    _SSB_QUESTION = re.compile(
        r"\b(vessels?|ships?|mmsi|imo|ais|fix(es)?|tracks?|hull|ssb|datasets?|sightings?)\b|"
        r"\b(movement|history|trajectory|route|positions?|first|last|gaps?|distance|speed|sog|near|within|radius|bounding|bbox|coordinates?|events?|associated|linked|complete|coverage|records?|identifiers?|association|associations)\b|"
        r"(near each other|proximity|associated with|linked to|within \d+\s*km|bounding box)|"
        r"(سفينة|السفينة|السفن|تتبع|إحداثيات|مجموعات البيانات|بيانات SSB|بالقرب من بعض|حركة|مسار|موقع|مواقع|أول|آخر|فجوة|فجوات|مسافة|سرعة|ضمن|نصف قطر|مرتبط|متصلة|أحداث|سجل|سجلات|ارتباط|ارتباطات|معرفات|رصد|كم|عدد)",
        re.IGNORECASE,
    )"""
if old not in s:
    print('MISS')
    raise SystemExit(1)
p.write_text(s.replace(old,new), encoding="utf-8")
print('ok')
