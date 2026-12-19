"""Shared pipeline construction for Phase 3.7-3.10 evaluation scripts.

The scripts mount this directory into a candidate-image container, so they use
only the application code baked into that image and the live development
services on the Docker network.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

HERE = Path(__file__).resolve().parent


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def build_pipeline(settings: Any):
    """Return (pipeline, factory, role_ids) for the configured chat user."""
    from sqlalchemy.orm import sessionmaker

    from app.core.settings import Settings
    from app.db.models import Role
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever
    from app.services.storage import LocalStorage

    if not isinstance(settings, Settings):
        settings = Settings()
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    with factory() as s:
        ssb_role = s.scalar(select(Role).where(Role.name == "chat_user"))
        if ssb_role is None:
            raise RuntimeError("chat_user role not found")
    return (
        QueryPipeline(
            settings,
            build_retriever(settings),
            factory,
            LocalStorage(settings.storage_root),
        ),
        factory,
        [ssb_role.id],
    )


_ARABIC_DIACRITICS = re.compile(r"[\u064b-\u0652\u0670\u0640]")
_TOKEN = re.compile(r"[A-Za-z0-9]+|[\u0600-\u06FF]+")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "did", "do", "does", "for",
    "from", "has", "have", "how", "in", "is", "it", "its", "of", "on", "or", "that",
    "the", "their", "there", "this", "to", "was", "were", "what", "which", "with",
    "كم", "ما", "ماذا", "هل", "في", "من", "على", "إلى", "عن", "مع", "هذا", "هذه",
    "ذلك", "التي", "الذي", "تم", "كان", "كانت", "سفينة", "السفينة", "عدد", "عدد",
    "نقاط", "نقطة", "مسجلة", "المسجلة", "بيانات", "البيانات", "وت", "و", "أو",
}


def normalize(text: str) -> str:
    """Search-only normalization (display text is never changed)."""
    text = unicodedata.normalize("NFKC", text or "").translate(_AR_DIGITS)
    text = _ARABIC_DIACRITICS.sub("", text)
    for a in "أإآ":
        text = text.replace(a, "ا")
    text = text.replace("ى", "ي").replace("ة", "ه")
    return " ".join(text.lower().split())


def tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(normalize(text)) if len(t) >= 3 and t not in _STOP}


NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
CITE_RE = re.compile(r"\[\d{1,3}\]")
_MACHINE_NOTE = re.compile(
    r"^(?:Note|تنبيه|Scope|Available raw rows|الصفوف الخام المتاحة|Coverage note|"
    r"Datasets examined|مجموعات البيانات المفحوصة|Records considered|"
    r"السجلات التي جرى النظر فيها|Not ingested|مصادر غير مُدخلة|"
    r"AMBIGUOUS NAME|IDENTITY CONFLICT|The name alone cannot identify|"
    r"اسم غامض|تعارض الهوية|الاسم وحده لا يحدد|The table on page|تعذّرت قراءة الجدول|"
    r"Check the original|Verify against the original|تحقق من الأصل|تحقق من الجدول)",
    re.IGNORECASE,
)


def clean_sentence(sentence: str) -> str:
    """Remove markers and machine notes before checking factual content."""
    s = CITE_RE.sub(" ", sentence or "")
    if _MACHINE_NOTE.match(s.strip()):
        return ""
    return s.strip()


def source_support(sentence: str, sources: list[Any]) -> dict[str, Any]:
    """Independent lexical source-support check (not a claim in the evidence ledger).

    A sentence is counted as source-supported only when every number in it and
    at least half of its content tokens appear in one of the passages actually
    offered to the generator. This is deliberately stricter than checking that
    a value or a citation exists somewhere. It cannot prove semantic entailment
    and is reported as a lexical proxy.
    """
    sent = clean_sentence(sentence)
    if not sent:
        return {"supported": True, "reason": "note"}
    stoks = tokens(sent)
    nums = NUM_RE.findall(normalize(sent))
    if len(stoks) < 2 and not nums:
        return {"supported": True, "reason": "short"}
    best: tuple[int, int] = (0, 0)
    for src in sources:
        st = normalize(getattr(src, "text", "") or "")
        have_nums = sum(1 for n in nums if n in st)
        have_toks = len(stoks & tokens(st))
        best = max(best, (have_nums, have_toks))
    supported = (not nums or best[0] == len(nums)) and (not stoks or best[1] / len(stoks) >= 0.5)
    return {
        "supported": bool(supported),
        "numbers": len(nums),
        "numbers_found": best[0],
        "content_tokens": len(stoks),
        "tokens_found": best[1],
        "reason": "source_text" if supported else "lexical_support_failed",
    }


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?؟])\s+|\n+", text or "") if s.strip()]


def citation_correct(text: str, sources: list[Any]) -> dict[str, Any]:
    markers = [int(x[1:-1]) for x in CITE_RE.findall(text or "")]
    valid = {s.n for s in sources}
    bad = [n for n in markers if n not in valid]
    unsupported = 0
    for sent in split_sentences(text):
        if not CITE_RE.search(sent):
            continue
        if not source_support(sent, sources)["supported"]:
            unsupported += 1
    return {
        "markers": len(markers),
        "invalid_markers": len(bad),
        "sentences_with_unsupported_citations": unsupported,
        "ok": not bad and unsupported == 0,
    }


def expected_checks(item: dict[str, Any], answer: Any) -> dict[str, bool]:
    text = answer.text or ""
    low = " ".join(text.split()).lower()
    checks: dict[str, bool] = {}
    for phrase in item.get("must_contain") or []:
        checks[f"contain:{phrase}"] = str(phrase).lower() in low
    emitted_numbers = set(NUM_RE.findall(normalize(text)))
    emitted_values = {float(n) for n in emitted_numbers}
    for number in item.get("must_numbers") or []:
        raw = str(number)
        try:
            numeric_ok = float(raw) in emitted_values
        except ValueError:
            numeric_ok = False
        checks[f"number:{raw}"] = raw in text or numeric_ok
    if item.get("expect_not_found"):
        checks["not_found"] = bool(answer.not_found)
    else:
        checks["non_empty"] = bool(text.strip())
    return checks
