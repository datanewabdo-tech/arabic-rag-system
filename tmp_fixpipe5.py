from pathlib import Path

p = Path("backend/app/generation/pipeline.py")
s = p.read_text(encoding="utf-8")
start = s.find("_SSB_QUESTION = re.compile(")
assert start != -1
end = s.find("re.IGNORECASE,\n    )", start)
assert end != -1
end = end + len("re.IGNORECASE,\n    )")
new = r'''_SSB_QUESTION = re.compile(
        r"\b(vessels?|ships?|mmsi|imo|ais|fix(es)?|tracks?|hull|ssb|datasets?|sightings?)\b|"
        r"\b(movement|history|trajectory|route|positions?|first|last|gaps?|distance|speed|sog|near|within|radius|bounding|bbox|coordinates?|events?|associated|linked|complete|coverage|records?|identifiers?|association|associations)\b|"
        r"(near each other|proximity|associated with|linked to|within \d+\s*km|bounding box)|"
        r"(سفينة|السفينة|السفن|تتبع|إحداثيات|مجموعات البيانات|بيانات SSB|بالقرب من بعض|حركة|مسار|موقع|مواقع|أول|آخر|فجوة|فجوات|مسافة|سرعة|ضمن|نصف قطر|مرتبط|متصلة|أحداث|سجل|سجلات|ارتباط|ارتباطات|معرفات|رصد|كم|عدد|ممثلة)",
        re.IGNORECASE,
    )'''
p.write_text(s[:start] + new + s[end:], encoding="utf-8")
print("ok")
