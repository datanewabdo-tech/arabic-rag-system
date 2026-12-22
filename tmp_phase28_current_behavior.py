"""Current deterministic SSB inventory behaviour (read-only, no LLM)."""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.services.storage import LocalStorage
from app.ssb.query import compute

QUESTIONS = [
    "Show all available vessel names in the SSB data.",
    "Show all available MMSI numbers.",
    "Show all available IMO numbers.",
    "How many unique vessels are represented in the ingested SSB data?",
    "Which datasets contain information about MSC LEA II?",
    "Which records contain MMSI 636018325?",
    "Which vessels have confirmed identifiers?",
    "Which records mention a vessel by name without establishing its identity?",
    "Are there conflicting identifiers associated with a vessel?",
    "How many records were examined, and how complete is the inventory?",
    "Which vessel records appear in multiple datasets?",
    "Show the evidence and source records supporting MSC LEA II's identity.",
    "اعرض جميع أسماء السفن المتاحة في بيانات SSB.",
    "اعرض جميع أرقام MMSI.",
    "اعرض جميع أرقام IMO.",
    "كم عدد السفن الفريدة الموجودة في البيانات؟",
    "ما مجموعات البيانات التي تحتوي على معلومات عن هذه السفينة MSC LEA II؟",
    "ما السفن التي تم تأكيد هويتها؟",
    "ما السفن التي ورد ذكرها بالاسم فقط؟",
    "اعرض السجلات المصدرية المرتبطة بهذه السفينة MSC LEA II.",
    "هل توجد تعارضات في هوية السفن أو أرقامها؟",
]


def main() -> int:
    s = Settings()
    session = sessionmaker(bind=get_engine(s))()
    storage = LocalStorage(s.storage_root)
    for q in QUESTIONS:
        r = compute(q, "ar" if any("\u0600" <= c <= "\u06ff" for c in q) else "en", [4], session, storage)
        print("=" * 90)
        print("Q:", q)
        if r is None:
            print("RESULT: no deterministic handler (falls through to retrieval/LLM)")
        else:
            print("RESULT:", r.sql)
            print((r.text or "")[:700])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
