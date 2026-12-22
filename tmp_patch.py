from pathlib import Path
p = Path('backend/app/ssb/query.py')
s = p.read_text(encoding='utf-8')

old = """#: Questions about which datasets the SSB knowledge base contains.
_DATASET_QUESTION = re.compile(
    r"\\b(datasets?|data sets?|inventory|derived|duplicates?|operational metadata|"
    r"which datasets|what datasets|what data is available|"
    r"not ingested|not indexed|ingested|knowledge base|source runs|collection job|"
    r"مجموعات البيانات|ما هي البيانات|البيانات المتاحة|غير مُدرجة|غير مدرجة|"
    r"مشتقة|مكررة|تشغيلية|قاعدة المعرفة)\\b",
    re.IGNORECASE,
)"""
assert old in s
new = """#: Questions about which datasets the SSB knowledge base contains.
_DATASET_QUESTION = re.compile(
    r"\\b(datasets?|data sets?|inventory|derived|duplicates?|operational metadata|"
    r"source runs|collection job|"
    r"مجموعات البيانات|غير مُدرجة|غير مدرجة|مشتقة|مكررة|تشغيلية)\\b"
    r"|\\b(which|what)\\s+(ssb\\s+)?(datasets?|data sets?)\\b"
    r"|\\bwhat data is available\\b"
    r"|\\bnot ingested\\b|\\bnot indexed\\b"
    r"|ما هي (مجموعات )?البيانات|البيانات المتاحة في قاعدة|قاعدة المعرفة",
    re.IGNORECASE,
)"""
s = s.replace(old, new)

old2 = """def compute(
    question: str, lang: str, roles: list[int], session: Session, storage: LocalStorage
) -> SsbResult | None:
    \"\"\"Deterministic SSB answer for a recognised question, else ``None``.\"\"\"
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
            )"""
assert old2 in s
new2 = """# A named vessel or a content/count question about a dataset's records is not an
# inventory request (e.g. "what data is available for MSC LEA II?" / "how many vessels
# are represented in the AIS fixes dataset?").
_VESSEL_NAMED = re.compile(
    r"\\b(mmsi|imo)\\s*[:#]?\\s*\\d+\\b|\\b\\d{7}\\b|\\b\\d{9}\\b|[A-Z]{2,}[A-Z0-9 -]{2,}",
    re.I,
)
_DATASET_CONTENT = re.compile(
    r"\\b(how many|count|number of|distinct|average|mean|median|min|max|total|top|most|fewest|least|"
    r"earliest|latest|first|last|gap|gaps|speed|sog|distance|track|movement|history|position|positions|"
    r"within|radius|bounding|bbox|near|event|events|records?|represented|exist)\\b|"
    r"كم|عدد|مميزة|مميز|أكثر|أقل|متوسط|أعلى|أدنى|أقدم|أحدث|أول|آخر|فجوة|فجوات|سرعة|مسافة|مسار|حركة|موقع|مواقع|ضمن|نصف قطر|مربع|أحداث|سجل|سجلات|ممثلة|موجودة",
    re.IGNORECASE,
)


def compute(
    question: str, lang: str, roles: list[int], session: Session, storage: LocalStorage
) -> SsbResult | None:
    \"\"\"Deterministic SSB answer for a recognised question, else ``None``.\"\"\"
    if _DATASET_QUESTION.search(question):
        # A vessel-specific question ("what data is available for MSC LEA II?") or a
        # numeric/content question about a named dataset's records is NOT an inventory
        # request - let the structured/vessel handlers answer it.
        vessel_named = bool(_VESSEL_NAMED.search(question)) and not re.search(
            r"\\bwhich datasets?\\b|ما هي (مجموعات )?البيانات", question, re.I
        )
        content_q = bool(_DATASET_CONTENT.search(question)) and bool(
            re.search(r"\\b(dataset|fixes|tracked|events|sightings|contacts|ais)\\b|بيانات|نقاط|سفن|أحداث|تتبع", question, re.I)
        )
        inventory_explicit = bool(
            re.search(r"\\bingested|not ingested|inventory|مُدرجة|غير مُدرجة|جرد\\b", question, re.I)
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
                )"""
s = s.replace(old2, new2)
p.write_text(s, encoding='utf-8')
print('ok')
