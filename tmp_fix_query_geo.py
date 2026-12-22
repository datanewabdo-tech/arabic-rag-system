from pathlib import Path

p = Path("backend/app/ssb/query.py")
s = p.read_text(encoding="utf-8")

old = """_COORD = re.compile(r"(-?\\d{1,3}(?:\\.\\d+)?)\\s*[,;]\\s*(-?\\d{1,3}(?:\\.\\d+)?)")
_COORD_CONTEXT = re.compile(r"coordinate|coordinates|lat|lon|إحداثيات|خط العرض|خط الطول", re.I)
_RADIUS = re.compile(
    r"(?:within|radius(?: of)?|inside|داخل|بنصف قطر|على بعد|ضمن)\\s*(\\d+(?:\\.\\d+)?)\\s*"
    r"(km|kilomet(?:er|re)s?|كم|كيلومتر)",
    re.IGNORECASE,
)
_BBOX = re.compile(r"bounding box|bbox|rectangle|box\\b|مستطيل|صندوق|منطقة محددة", re.IGNORECASE)"""
if old not in s:
    print("MISS")
    raise SystemExit(1)
new = r"""_COORD = re.compile(r"(-?\d{1,3}(?:\.\d+)?)\s*[,;]\s*(-?\d{1,3}(?:\.\d+)?)")
_COORD_CONTEXT = re.compile(r"coordinate|coordinates|lat|lon|إحداثيات|خط العرض|خط الطول", re.I)
# Arabic spelled numbers used in radius questions ("خمسة كيلومترات").
_AR_NUM = {"خمسة": 5, "عشرة": 10, "عشر": 10, "واحد": 1, "اثنين": 2, "ثلاثة": 3, "اربعة": 4, "أربعة": 4}
_RADIUS = re.compile(
    r"(?:within|radius(?: of)?|inside|داخل|بنصف قطر|على بعد|ضمن)\s*"
    r"(?P<n>\d+(?:\.\d+)?|خمسة|عشرة|عشر|واحد|اثنين|ثلاثة|اربعة|أربعة)\s*"
    r"(km|kilomet(?:er|re)s?|كم|كيلومتر|كيلومترات)",
    re.IGNORECASE,
)
_BBOX = re.compile(r"bounding box|bbox|rectangle|box\b|مستطيل|صندوق|منطقة محددة|بين خط", re.IGNORECASE)
# Range forms: "latitude 9-11 and longitude 19-21" / "latitude 9 to 11 and longitude 19 to 21"
_LAT_RANGE = re.compile(r"lat(?:itude)?\s*(-?\d{1,3}(?:\.\d+)?)\s*(?:-|to|..|إلى)\s*(-?\d{1,3}(?:\.\d+)?)", re.I)
_LON_RANGE = re.compile(r"lon(?:gitude)?\s*(-?\d{1,3}(?:\.\d+)?)\s*(?:-|to|..|إلى)\s*(-?\d{1,3}(?:\.\d+)?)", re.I)"""
s = s.replace(old, new)

old2 = r'''def _coords(question: str) -> list[tuple[float, float]]:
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
    return out'''
new2 = r'''def _coords(question: str) -> list[tuple[float, float]]:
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
            if -90 <= a_lat <= 90 and -90 <= b_lat <= 90 and -180 <= a_lon <= 180 and -180 <= b_lon <= 180:
                out = [(a_lat, a_lon), (b_lat, b_lon)]
    return out'''
if old2 not in s:
    print("MISS2")
    raise SystemExit(1)
s = s.replace(old2, new2)

old3 = '''        m = _RADIUS.search(question)
        if not m:
            return None
        radius = float(m.group(1))'''
new3 = '''        m = _RADIUS.search(question)
        if not m:
            return None
        raw = m.group("n")
        radius = float(_AR_NUM.get(raw, raw))'''
if old3 not in s:
    print("MISS3")
    raise SystemExit(1)
s = s.replace(old3, new3)
p.write_text(s, encoding="utf-8")
print("ok")
