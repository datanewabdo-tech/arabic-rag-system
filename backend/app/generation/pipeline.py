"""Query pipeline after authentication (CLAUDE.md §7 steps 2-8, §6, §8).

condense (follow-ups) -> detect language (code) -> route (rule hints + LLM JSON) ->
route handler (retrieval / summary / compare / text-to-SQL / metadata / chitchat) ->
answer with numbered sources -> citation check -> language post-check.

Rules enforced in code, not left to the LLM:
* Nothing is generated from documents the user cannot read: retrieval filters inside
  Qdrant, SQL sees only permitted tables, metadata lists only permitted documents.
* No source passes the relevance threshold -> the fixed "not found" answer, without a
  generation call.
* Citation markers must point to a provided source; invalid markers are removed and
  counted.
* The answer language must match the question language: one regeneration with a stronger
  reminder, then a translation call (§6 post-check).
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.language import detect_language
from app.core.settings import Settings
from app.core.textutils import is_repeat, line_tokens
from app.db.models import Chunk, Document, DocumentRole, DocumentVersion, Unit
from app.generation.answer_state import (
    CONFLICTING_IDENTITY,
    MISSING_INPUT,
    NOT_RETRIEVED,
    RELATIONSHIP_UNESTABLISHED,
    has_refusal,
    refusal_only,
    split_answer,
    strip_notes,
)
from app.generation.prompts import PromptTemplate, load_prompt
from app.generation.safety import (
    designation_conflicts,
    has_foreign_script,
    number_conflicts,
    stem,
    strip_foreign_tokens,
    table_coverage_gaps,
)
from app.generation.table_sql import (
    SQLRejected,
    format_result,
    permitted_tables,
    run_sql,
)
from app.generation.tablecalc import compute as compute_table
from app.generation.tablecalc import merge_rows
from app.generation.tablecalc import render as render_table
from app.ingestion.enrich import EnrichmentClient
from app.retrieval.search import Retriever, Section
from app.services.storage import Storage
from app.tables.extract import STRUCTURE_MIN

NOT_FOUND = {
    "ar": "لم يتم العثور على هذه المعلومة في المستندات المتاحة.",
    "en": "This information was not found in the available documents.",
}
# A reply that contains the fallback sentence plus at least this much other prose is a
# real answer (Qwen3 sometimes appends the sentence); only a fallback-only reply is refused.
NOT_FOUND_MIN_CONTENT = 40
LANG_NAME = {"ar": "Arabic", "en": "English"}
# Prompt versions in use (others: v1). Changing a version changes the LLM cache key.
PROMPT_VERSIONS = {
    "sql": "v2",
    "router": "v2",
    "answer_ar": "v6",
    "answer_en": "v6",
    "completeness": "v1",
    "premise": "v1",
    "ssb_plan": "v1",
}
ROUTES = {"fact", "summary", "compare", "table_calc", "metadata", "chitchat"}
#: A source chunk is suspect below this extraction quality score, or when its unit's
#: quality reasons mention corruption - the answer then carries a one-line warning.
UNRELIABLE_QUALITY = 0.5
_SUSPECT_QUALITY_FLAGS = (
    "reversed Arabic words",
    "suspected_corrupted_arabic_text_layer",
    "corrupted text layer",
    "split/isolated Arabic letters",
    "table_structure",
)
_CITE = re.compile(r"\[(\d{1,2})\]")
#: Questions that ask for more than one component: the completeness verifier runs on them.
_PROGRESS = re.compile(
    r"(progress|advanced|improved|despite|however|has made|تقدم|رغم|بالرغم|غير أن|أحرز)",
    re.IGNORECASE,
)
_MULTI_PART = re.compile(
    r"\b(and|why|compare|progress|between|during|each|every|both)\b|(?<!\S)و(?=[\u0600-\u06FF])|"
    r"(لماذا|قارن|مقارنة|التقدم|تقدم|بين|خلال|كل|جميع)",
    re.IGNORECASE,
)
#: "What does <document> say about <topic>?" shapes: their answer must rest on a
#: source that actually addresses the topic, not on a neighbouring provision.
_DOC_TOPIC = re.compile(
    r"\bwhat does\b.+\bsay about\b|\baccording to\b|\bdoes\b.+\b(mention|address|cover|discuss)\b|"
    r"\bwhat (is|are)\b.+\b(about|regarding|concerning)\b|"
    r"(ماذا يقول|ما الذي يقوله|وفقا|وفقًا|حسب|هل يذكر|هل تذكر|هل يتضمن|هل تتضمن|ما ورد|بخصوص|فيما يتعلق)",
    re.IGNORECASE,
)
#: An answer that explicitly says the topic is absent from the documents.
_NON_MENTION = re.compile(
    r"(does not|doesn't|did not|is not|no)\s+(mention|address|discuss|cover|contain)|"
    r"\bnot mentioned\b|\bno mention\b|"
    r"(لا|لم)\s+(يذكر|تذكر|يرد|ترد|يتضمن|تتضمن|يتناول|تتناول)|غير مذكور|لا يوجد ذكر",
    re.IGNORECASE,
)
_CHITCHAT = re.compile(
    r"^\W*(السلام عليكم|مرحبا|أهلا|اهلا|شكرا|شكراً|صباح الخير|مساء الخير|hi|hello|hey|thanks|"
    r"thank you|good (morning|evening)|bye|مع السلامة)\W*$",
    re.IGNORECASE,
)
_CHITCHAT_PREFIX = re.compile(
    r"^\W*(السلام عليكم|مرحبا|أهلا|اهلا|شكرا|شكراً|صباح الخير|مساء الخير|hi|hello|hey|thanks|"
    r"thank you|good (morning|evening)|bye|مع السلامة)",
    re.IGNORECASE,
)


def _is_small_talk(q: str) -> bool:
    """A greeting/thanks, optionally followed by a short polite tail.

    The anchored form alone missed "السلام عليكم، شكراً لمساعدتك" and sent it to
    the router. A short tail (≤3 words, no digits, no document words) stays small
    talk; "thanks, now summarize the budget" does not.
    """
    text = q.strip()
    if len(text.split()) > 8:
        return False
    if _CHITCHAT.match(text):
        return True
    m = _CHITCHAT_PREFIX.match(text)
    if not m:
        return False
    rest = text[m.end() :]
    return len(rest.split()) <= 3 and not re.search(r"\d", rest) and not _DOC_QUESTION.search(rest)


#: Source-family hints for corpus-aware retrieval. Only terms that are strongly
#: specific to one corpus are listed: words that exist in both (Houthi, Yemen,
#: TARANIS, Egypt, ships in the Houthi report) stay ambiguous on purpose.
_SSB_HINT = re.compile(
    r"\b(ssb|mmsi|imo|ais|hull|fixes|telegram|map[- ]event|drone|thermal|ukmto|"
    r"sighting|sightings|screening|vessel[- ]event|area contact|tracked vessel)\b|"
    r"(تليجرام|طائرة مسيرة|الرصد الحراري|إحداثيات|تتبع السفن)",
    re.IGNORECASE,
)
#: Structured SSB intents: these are computed, never generated free-form.
#: Dataset-discovery questions are answered from the document registry.
_DATASET_HINT = re.compile(
    r"\b(datasets?|data sets?|inventory|derived|duplicates?|operational metadata)\b|"
    r"\b(which|what)\s+data\b|\bdata available\b|"
    r"(مجموعات البيانات|البيانات المتاحة|المخزون)",
    re.IGNORECASE,
)
_SSB_INTENT = re.compile(
    r"movement|history|track|\bfix(es)?\b|distance|speed|\bgaps?\b|nearby|proximity|"
    r"near each other|close to|how many|first|last|visit|activity|per day|"
    r"mention|sighting|vessel called|find the vessel|(?:which|what)\s+vessel|"
    r"vessel\s+(?:has|called|named)|\bhave\s+(?:mmsi|imo)\b|"
    r"all (available )?(ssb )?(vessels?|ships?)|جميع السفن|كل السفن|"
    r"السفينة المسماة|ابحث عن السفينة|أي سفينة|ما السفينة|السفينة ذات|ذات\s+(?:mmsi|imo)|"
    r"where (was|is)|positions?|associated|linked|bounding box|within \d+\s*km|"
    r"time range|time coverage|period covered|covered period|what range|"
    r"red sea|gulf|suez|bab el|mediterranean|inside|derived|duplicates?|inventory|"
    r"operational metadata|"
    r"(حركة|تتبع|مسار|نقاط|مسافة|سرعة|فجوة|فجوات|انقطاع|رصد|قريب|بالقرب|كم عدد|أول|آخر|أحدث|احدث|زار|النشاط|"
    r"الفترة الزمنية|التغطية الزمنية|ما هي تغطية|ما النطاق الزمني|"
    r"أين|اين|مواقع|مرتبط|متصلة|داخل|البحر|خليج|قناة)",
    re.IGNORECASE,
)
_MAIN_HINT = re.compile(
    r"\b(imf|egp|sdr|quota|udhr|primary balance|gdp|inflation|fiscal|budget|nspo|airtravel|"
    r"performance criteria|memorandum|public business sector)\b|"
    r"(صندوق النقد|الحصة|الإعلان العالمي|حقوق الإنسان|الموازنة|الناتج المحلي|التضخم|الميزان الأولي)",
    re.IGNORECASE,
)
#: Unambiguous maritime nouns: with a structured intent these questions do not
#: need the router LLM. Generic words ("records", "coverage", "first") are not
#: enough on their own, so a budget/document question is never caught here.
_SSB_STRONG = re.compile(
    r"\b(vessels?|ships?|mmsi|imo|ais|fix(es)?|ssb|maritime|sightings?|tracked)\b|"
    r"(سفينة|السفينة|السفن|إحداثيات|المتتبعة|الملاحية|البحرية)",
    re.IGNORECASE,
)


def structured_fast_path(question: str) -> bool:
    """True when the route is unambiguous from the question alone (no LLM call).

    Requires an unambiguous maritime noun AND a structured intent, and excludes
    narrative/document questions: "what does the report say about our vessels"
    is a reading question, not a table query.
    """
    q = question or ""
    return bool(
        _SSB_STRONG.search(q)
        and _SSB_INTENT.search(q)
        and not _NARRATIVE_HINT.search(q)
        and not _DOC_QUESTION.search(q)
    )


def corpus_hint(question: str) -> str | None:
    """Which source family a question targets, when it clearly targets one."""
    from app.core.corpus import MAIN, SSB

    ssb = bool(_SSB_HINT.search(question or ""))
    main = bool(_MAIN_HINT.search(question or ""))
    if ssb == main:  # both or neither: search every corpus fairly
        return None
    return SSB if ssb else MAIN


#: Narrow, explicit user restrictions. Inferred routing hints may be broadened
#: by corrective retrieval; an explicit "only these documents" instruction may
#: never be. "Main" here means the non-SSB knowledge base.
_EXPLICIT_CORPUS = re.compile(
    r"\b(?:in|from|within|inside|using|restrict(?:ed)?\s+.{0,40}\bto)\s+"
    r"(?:the\s+)?([\w\- ]{2,40}?)\s+"
    r"(?:documents?|dataset|data|files?|records?|corpus)\b|"
    r"\bonly\s+(?:the\s+)?([\w\- ]{2,40}?)\s+"
    r"(?:documents?|dataset|data|files?|records?|corpus)\b|"
    r"([\w\- ]{2,40}?)\s+(?:documents?|dataset|data|files?|records?|corpus)\s+only\b|"
    r"(?:في|ضمن|داخل|من)\s+(?:مستندات|بيانات|سجلات|ملفات)?\s*([\w\- ]{2,40}?)\s*"
    r"(?:فقط|وحدها)",
    re.IGNORECASE,
)
_EXPLICIT_SSB = re.compile(r"\b(?:ssb|maritime)\b", re.IGNORECASE)


def explicit_corpus_restriction(question: str) -> str | None:
    """Return a corpus family only when the user explicitly limited the search."""
    from app.core.corpus import MAIN, SSB

    match = _EXPLICIT_CORPUS.search(question or "")
    if not match:
        # Arabic often places "only" before the family, e.g. "فقط في SSB".
        if re.search(r"(?:فقط|وحدها).{0,30}\bSSB\b", question or "", re.IGNORECASE):
            return SSB
        return None
    families = " ".join(g for g in match.groups() if g)
    return SSB if _EXPLICIT_SSB.search(families) else MAIN


_METADATA = re.compile(
    r"(ما|ماهي|ما هي) (المستندات|الملفات|الوثائق)|أي (المستندات|الملفات)|"
    r"\b(which|what) (documents|files)\b|\buploaded\b|تم رفع",
    re.IGNORECASE,
)
# Content questions about a document/report must never be routed to chitchat.
_DOC_QUESTION = re.compile(
    r"(التقرير|المستند|الوثيقة|الملف|السياسة|العقد|اللائحة|المحضر|الدليل|المذكرة|"
    r"policy|report|document|contract|memo|minutes|regulation)",
    re.IGNORECASE,
)
# Narrative questions ("what does the report say about X") are answered from
# passages, not by running SQL on a table that happens to share a word.
_NARRATIVE_HINT = re.compile(
    r"\bwhat does\b.{0,80}\b(say|state|report|describe)\b|\baccording to\b|"
    r"ما الذي يقول|ماذا يقول|وفقا|وفقًا|حسب التقرير",
    re.IGNORECASE,
)
#: A question that only makes sense with a supplied referent ("this news item").
_DEICTIC = re.compile(
    r"\bthis (news item|news|document|report|record|article|message|item|table|vessel)\b|"
    r"\bthat vessel in the (document|news item|report|record)\b|"
    r"هذا (المستند|السجل|الخبر|التقرير|المقطع|الوثيقة|الجدول)|هذه (السفينة|الوثيقة)|"
    r"السفينة المذكورة في",
    re.IGNORECASE,
)
#: An identifier or an explicit vessel name in the question itself is a referent.
#: Name tokens are 2+ uppercase characters so ordinary sentence words ("What")
#: are never mistaken for a vessel name.
_EXPLICIT_ID = re.compile(r"\b\d{7,9}\b|\b[A-Z0-9]{2,}(?:[ .-][A-Z0-9]{2,})+\b")
INSUFFICIENT_REFERENT = {
    "en": (
        "INSUFFICIENT REFERENT: no news item, document or record was provided, and no "
        "vessel name or MMSI/IMO is given. Provide the item (or its vessel name/identifier). "
        "A name alone would be a lead, never a confirmed identity."
    ),
    "ar": (
        "مرجع غير كافٍ: لم يُقدَّم الخبر أو المستند أو السجل، ولم يُذكر اسم سفينة أو "
        "MMSI/IMO. قدّم العنصر (أو اسم السفينة/المعرّف). الاسم وحده مؤشر محتمل وليس هوية مؤكدة."
    ),
}
CONTEXT_LIMITED = {
    "en": "Note: the answer uses {n} of {total} retrieved sources; the rest were dropped "
    "to fit the context limit.",
    "ar": "ملاحظة: الإجابة تستخدم {n} من {total} مصدرًا مسترجعًا؛ أُسقط الباقي لتجاوز حد السياق.",
}


_IDENTITY_DEICTIC = re.compile(
    r"this vessel|that vessel|هذه السفينة|السفينة المذكورة|this mmsi|this imo|"
    r"\bits (mmsi|imo|identity|vessel)\b|هويتها|معرفها",
    re.IGNORECASE,
)
_IDENTITY_INTENT = re.compile(
    r"\bwhich (mmsi|imo)\b|\bbelongs to the vessel\b|\bidentify the vessel\b|"
    r"\bwhat (is )?(its|the) (mmsi|imo)\b|\bwhat (mmsi|imo)\b|"
    r"ما هو (mmsi|imo)|ما الـ?(mmsi|imo)|ما (mmsi|imo)|أي سفينة|هوية السفينة",
    re.IGNORECASE,
)
_VESSEL_FOLLOWUP = re.compile(
    r"\bits\b|\bthis vessel\b|\bthat vessel\b|هذه السفينة|سجلها|موقعها|هويتها",
    re.IGNORECASE,
)


def _history_referent(history: list[tuple[str, str]] | None) -> str | None:
    """An exact MMSI/IMO the *user* supplied earlier - never the assistant's text.

    Assistant messages are LLM output (possibly a summary), so they are never
    treated as identity evidence. An ambiguous or name-only mention yields
    nothing and the follow-up is clarified again.
    """
    from app.ssb.inventory import imo_check_digit

    for who, text in reversed(history or []):
        if str(who).lower() not in ("user", "human"):
            continue
        for m in re.finditer(r"\b(\d{9})\b|\b(\d{7})\b", text or ""):
            value = m.group(1) or m.group(2)
            if m.group(1) or imo_check_digit(value or ""):
                return value
    return None


def _missing_referent(question: str, history: list[tuple[str, str]] | None) -> bool:
    """True when a deictic question has no trustworthy referent.

    Identity claims ("which MMSI belongs to ...") need an exact identifier
    supplied by the user earlier; document/record references may be resolved by
    condensation when any history exists.
    """
    if _EXPLICIT_ID.search(question):
        return False
    vessel_followup = bool(_VESSEL_FOLLOWUP.search(question)) and any(
        str(who).lower() in ("user", "human")
        and re.search(r"vessel|ship|mmsi|imo|سفينة|السفينة", text or "", re.IGNORECASE)
        for who, text in history or []
    )
    if (
        not _DEICTIC.search(question)
        and not _IDENTITY_DEICTIC.search(question)
        and not vessel_followup
    ):
        return False
    if _IDENTITY_DEICTIC.search(question) or _IDENTITY_INTENT.search(question):
        return _history_referent(history) is None
    if vessel_followup:
        # A vessel follow-up after a name-only turn is clarified again: a name is
        # never promoted to identity by a later turn.
        return _history_referent(history) is None
    return not history


# List/table/"all cases between years" questions need more passages than a fact lookup.
_LIST_TABLE = re.compile(
    r"(اذكر|\bجميع\b|\bكل\b|جدول|قائمة|الحالات|العمليات|قرارات|بين\s+\d{4}\s+و|"
    r"\b(list|all|each|every|table|cases|operations?|resolutions?)\b|\bbetween\s+\d{4}\s+and)",
    re.IGNORECASE,
)
# One retry when a list question is refused even though passages were retrieved: ask for
# every element the passages mention (titles and URLs included), never outside knowledge.
RETRY_REMINDER = {
    "ar": (
        "تنبيه: المقاطع أعلاه تتعلق بالسؤال. استخرج منها ما يمكن الإجابة به، واذكر كل عنصر "
        "ورد فيها بصدد السؤال مع رقم المقطع، بما في ذلك ما يرد منها في عناوين الوثائق أو "
        "روابطها. لا تستخدم معرفة خارجية."
    ),
    "en": (
        "Note: the passages above are relevant to the question. Extract what answers it and "
        "name every element they mention, with its passage number, including elements that "
        "appear in document titles or URLs. Do not use outside knowledge."
    ),
}
#: Safety margin (tokens) kept free below the model's context limit.
CONTEXT_SAFETY_MARGIN = 128
#: Only used when the model server cannot count tokens (tests, LLM down): deliberately
#: pessimistic, because Arabic tables are ~1.4-1.8 chars/token.
FALLBACK_CHARS_PER_TOKEN = 1.8


def estimate_tokens(text: str) -> int:
    """Conservative token estimate used only when the model tokenizer is unreachable."""
    return max(1, int(len(text or "") / FALLBACK_CHARS_PER_TOKEN) + 1)


TASKS: dict[str, str | dict[str, str]] = {
    "fact": "",
    "summary": {
        "ar": "المهمة: لخّص المستند المحدد من المصادر في فقرة قصيرة أو نقاط، مع أرقام المصادر.",
        "en": "Task: summarise the identified document from the sources, briefly, with "
        "source numbers.",
    },
    "compare": {
        "ar": "المهمة: قارن بين المستندات أو القيم المطلوبة مقارنة منظمة (نقاط أو جدول قصير)، "
        "مع ذكر مصدر كل قيمة.",
        "en": "Task: compare the requested documents or values in a structured way (bullets "
        "or a short table), citing the source of each value.",
    },
    "table_calc": {
        "ar": "المهمة: المصدر [1] نتيجة استعلام محسوبة من جدول المستند. أجب منها مباشرة "
        "واستشهد بها.",
        "en": "Task: source [1] is a query result computed from the document's table. "
        "Answer from it directly and cite it.",
    },
    "metadata": {
        "ar": "المهمة: السؤال عن المستندات نفسها. اذكر المستندات المناسبة من القائمة بأسمائها "
        "مع أرقام مصادرها.",
        "en": "Task: the question is about the documents themselves. Name the matching "
        "documents from the list, with their source numbers.",
    },
}


@dataclass
class SourceRef:
    """A numbered source given to the generator."""

    n: int
    kind: str  # section | summary | sql | document
    file_name: str
    version_id: str
    document_id: str
    page: int | None = None
    slide: int | None = None
    sheet: str | None = None
    heading_path: str | None = None
    chunk_ids: list[str] = field(default_factory=list)
    text: str = ""
    #: True when the page this source comes from is a structurally unreliable
    #: table or corrupt extraction: its numbers may not be quoted as authoritative.
    unreliable: bool = False

    def label(self) -> str:
        """Human-readable location."""
        loc = (
            f"page {self.page}"
            if self.page
            else f"slide {self.slide}"
            if self.slide
            else f"sheet {self.sheet}"
            if self.sheet
            else self.heading_path or ""
        )
        return f"{self.file_name}" + (f" — {loc}" if loc else "")


@dataclass
class Answer:
    """Pipeline output."""

    question: str
    standalone_question: str
    language: str
    route: str
    text: str
    not_found: bool
    sources: list[SourceRef]
    cited: list[int]
    invalid_citations: int = 0
    citations_reattached: int = 0
    language_fix: str | None = None  # None | regenerated | translated | failed
    sql: str | None = None
    llm_error: str | None = None
    timings_ms: dict[str, float] = field(default_factory=dict)
    retrieval_candidates: list[dict[str, Any]] = field(default_factory=list)
    #: Why the answer is absent or limited (app.generation.answer_state).
    answer_state: str | None = None
    #: Deterministic claim-verification summary (Phase 3.7; never the raw ledger).
    verification: dict[str, Any] | None = None
    #: Coverage/limitations statements that are safe for the caller to see.
    coverage: list[str] | None = None
    #: Bounded corrective-retrieval trace (not raw evidence).
    corrective: dict[str, Any] | None = None


class QueryPipeline:
    """Answers one question for a user (role ids)."""

    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        session_factory: Callable[[], Session],
        storage: Storage,
        llm: EnrichmentClient | None = None,
        stats: Counter[str] | None = None,
    ) -> None:
        """``llm`` defaults to the cached client on the ``LLM_*`` endpoint."""
        self.settings, self.retriever = settings, retriever
        self.session_factory, self.storage = session_factory, storage
        self.llm = llm or EnrichmentClient(settings, section="llm")
        self.stats: Counter[str] = stats if stats is not None else Counter()
        self.prompts: dict[str, PromptTemplate] = {
            n: load_prompt("generation", n, PROMPT_VERSIONS.get(n, "v1"))
            for n in (
                "answer_ar",
                "answer_en",
                "condense",
                "router",
                "sql",
                "chitchat",
                "translate_answer",
                "completeness",
                "premise",
                "ssb_plan",
            )
        }

    # ------------------------------------------------------------------ helpers
    # Answer A/B (Qwen3-8B-AWQ, Dec 2026): no-think answers were equal or better, never
    # emptied by hidden reasoning, and far fewer runs hit the token limit. Answer calls
    # therefore use no-think too; the LLM client still retries on length/empty output.
    _NO_THINK = {"router", "condense", "chitchat", "translate_answer", "answer_ar", "answer_en", "ssb_plan"}

    def _call(
        self, name: str, values: dict[str, str], *, no_think: bool | None = None
    ) -> tuple[str | None, str | None]:
        use_no_think = (name in self._NO_THINK) if no_think is None else no_think
        with self.session_factory() as s:
            r = self.llm.complete(s, self.prompts[name], values, self.stats, no_think=use_no_think)
            s.commit()
        return r.text, (r.error if r.text is None else None)

    @property
    def model_label(self) -> str:
        """Provider host + model, recorded in reports."""
        return self.llm.model_label

    # ------------------------------------------------------------------ entry
    def answer(
        self,
        question: str,
        role_ids: list[int],
        history: list[tuple[str, str]] | None = None,
        previous_language: str | None = None,
    ) -> Answer:
        """Full pipeline for one question."""
        t: dict[str, float] = {}
        t0 = time.perf_counter()
        lang = detect_language(question, previous_language) or previous_language or "ar"  # type: ignore[arg-type]
        standalone = question
        if history:
            hist = "\n".join(
                f"{who}: {text}" for who, text in history[-max(self.settings.history_turns, 1) :]
            )
            text, _ = self._call(
                "condense",
                {"history": hist, "question": question, "language_name": LANG_NAME[lang]},
            )
            if text and text.strip():
                standalone = text.strip().splitlines()[0]
        t["condense"] = (time.perf_counter() - t0) * 1000
        if _missing_referent(question, history) or _missing_referent(standalone, history):
            # A deictic question without the item it refers to cannot be answered:
            # retrieving a random vessel table and picking an identity is forbidden.
            return Answer(
                question,
                standalone,
                lang,
                "fact",
                INSUFFICIENT_REFERENT[lang],
                True,
                [],
                [],
                answer_state=MISSING_INPUT,
            )

        t0 = time.perf_counter()
        route = self._route(standalone)
        t["route"] = (time.perf_counter() - t0) * 1000

        handler = {
            "chitchat": self._chitchat,
            "table_calc": self._table_calc,
            "metadata": self._metadata,
            "summary": self._summary,
            "compare": self._compare,
        }.get(route, self._fact)
        ans = handler(question, standalone, lang, role_ids, t)
        ans.route = route if ans.route == "" else ans.route
        ans.timings_ms = {**t, "total": sum(t.values())}
        ans = self._identity_post_check(ans, role_ids)
        return self._verify(ans, standalone)

    # ------------------------------------------------------------------ evidence
    def _verify(self, ans: Answer, question: str) -> Answer:
        """Deterministic claim verification (Phase 3.7, VERIFIER_MODE)."""
        return apply_verification(ans, question, self.settings.verifier_mode)

    def _identity_post_check(self, ans: Answer, role_ids: list[int]) -> Answer:
        """Deterministic identity-safety labels on every route, before emission.

        Uses the SSB identity index and the evidence text the answer was built
        from - never capitalisation. Valid identifier links are left alone;
        name-only, ambiguous and conflicting mentions get an explicit label.
        """
        if not ans.text or ans.route == "chitchat":
            return ans
        from app.generation.identity_guard import already_labelled, identity_findings, render
        from app.ssb.inventory import name_identity_index

        if already_labelled(ans.text):
            return ans
        with self.session_factory() as s:
            index = name_identity_index(s, role_ids, self.storage)
        evidence = " ".join(src.text or "" for src in ans.sources or [])
        findings = identity_findings(ans.text, evidence, index)
        if not findings:
            return ans
        label = render(findings, ans.language)
        if not label:
            return ans
        ans.text = ans.text.rstrip() + "\n\n" + label
        if ans.answer_state is None:
            cats = {f.category for f in findings}
            ans.answer_state = (
                CONFLICTING_IDENTITY
                if cats & {"AMBIGUOUS_NAME", "IDENTITY_CONFLICT"}
                else RELATIONSHIP_UNESTABLISHED
            )
        return ans

    def _route(self, q: str) -> str:
        words = q.split()
        doc_q = bool(_DOC_QUESTION.search(q))
        if _DATASET_HINT.search(q) and (
            re.search(r"\bssb\b", q, re.IGNORECASE) or self._SSB_QUESTION.search(q)
        ):
            # Dataset/inventory questions are answered from the registry, never
            # by a vector search or small talk. The inventory answer states that
            # it covers the SSB datasets.
            return "metadata"
        if _is_small_talk(q) and len(words) <= 8 and not doc_q:
            return "chitchat"
        if structured_fast_path(q):
            # Clear structured question: skip the router LLM entirely.
            return "table_calc"
        text, _ = self._call(
            "router",
            {"question": q, "language_name": LANG_NAME.get(detect_language(q) or "ar", "Arabic")},
        )
        route = "fact"
        if text:
            try:
                route = str(json.loads(_json_part(text)).get("route", "fact")).strip().lower()
            except (json.JSONDecodeError, AttributeError):
                route = "fact"
        if route not in ROUTES:
            route = "fact"
        # Rule hints: listing docs -> metadata; content questions about docs -> never chitchat.
        if route == "fact" and _METADATA.search(q):
            route = "metadata"  # questions about the documents themselves
        if route == "fact" and _DATASET_HINT.search(q) and re.search(r"\bssb\b", q, re.IGNORECASE):
            route = "metadata"  # dataset discovery is answered from the registry, not vectors
        if route == "chitchat" and doc_q:
            route = "fact"
        if route == "fact" and self._SSB_QUESTION.search(q) and _SSB_INTENT.search(q):
            # Vessel/AIS questions are computed deterministically by the SSB layer,
            # which is reached through the table route.
            route = "table_calc"
        if (
            route == "table_calc"
            and _NARRATIVE_HINT.search(q)
            and not re.search(r"\bhow many\b|\bcount\b|عدد|كم\b", q, re.IGNORECASE)
        ):
            # "What does the report say about X" is a reading question: the SQL
            # lane must not answer it from a table that shares a word.
            route = "fact"
        if route in ("fact", "metadata") and self._SSB_QUESTION.search(q):
            # A question the deterministic vessel inventory recognises is routed
            # to it even when the classifier said "metadata" (e.g. "Show all
            # available SSB vessels"): the inventory is the authoritative answer.
            from app.ssb.inventory import parse_request as inventory_request

            if inventory_request(q) is not None:
                route = "table_calc"
        return route

    # ------------------------------------------------------------------ routes
    def _fact(
        self,
        question: str,
        standalone: str,
        lang: str,
        roles: list[int],
        t: dict[str, float],
        *,
        top_k: int | None = None,
        task: str = "fact",
    ) -> Answer:
        t0 = time.perf_counter()
        if top_k is None and _LIST_TABLE.search(standalone):
            # Lists/tables/"all cases between years" need more passages; other routes
            # already pass their own top_k and the rerank threshold is unchanged.
            top_k = self.settings.retrieval.list_question_top_k
        hint = corpus_hint(standalone)
        explicit = explicit_corpus_restriction(standalone)
        res = self.retriever.search(standalone, roles, top_k=top_k, corpus=hint)
        # Phase 3.8: one bounded corrective attempt, only when the first
        # retrieval found nothing and an inferred corpus filter was applied.
        # The alternative is the same query with the same permissions and no
        # filter: no new model, no LLM rewrite and no threshold change. An
        # explicit user restriction is never removed.
        mode = self.settings.corrective_retrieval_mode
        corrective: dict[str, Any] | None = None
        if mode != "off" and hint is not None:
            corrective = {
                "attempted": False,
                "inferred_hint": hint,
                "explicit_restriction": explicit,
                "hint_removed": False,
                "enabled": mode == "on",
            }
            if res.not_found and explicit is None:
                corrective["attempted"] = True
                self.stats["corrective_attempted"] += 1
                alt0 = time.perf_counter()
                alt = self.retriever.search(standalone, roles, top_k=top_k)
                t["corrective"] = (time.perf_counter() - alt0) * 1000
                if alt.hits:
                    self.stats["corrective_helped"] += 1
                    corrective["hint_removed"] = True
                    if mode == "on":
                        res = alt
                else:
                    self.stats["corrective_no_change"] += 1
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        cands = [
            {
                "file": h.file_name,
                "version_id": h.version_id,
                "document_id": h.document_id,
                "score": h.rerank_score,
            }
            for h in res.candidates
        ]
        if res.not_found:
            a = self._not_found(question, standalone, lang, task)
            a.retrieval_candidates = cands
            a.corrective = corrective
            return _attach_coverage(a, res, lang)
        sections = res.sections
        if len(sections) > 6:
            # Light per-document diversity: one document cannot fill the context
            # when several are relevant (rank order is preserved).
            sections = _diverse(sections, per_doc=4, docs=8)
        if task == "compare":
            # at most 2 sections per document so one document cannot crowd out the others;
            # up to 5 documents (a cap of 3 dropped the 2nd compared document in q130)
            sections = _diverse(sections, per_doc=2, docs=5)
        sources = _sources_from_sections(sections)
        a = self._generate(
            question, standalone, lang, task, sources, t, match_text=res.translation or ""
        )
        a.retrieval_candidates = cands
        a.corrective = corrective
        return _attach_coverage(a, res, lang)

    def _compare(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        ssb = self._ssb_structured(question, standalone, lang, roles, route="compare")
        if ssb is not None:
            return ssb
        return self._fact(question, standalone, lang, roles, t, top_k=10, task="compare")

    def _summary(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        t0 = time.perf_counter()
        res = self.retriever.search(standalone, roles, top_k=12, corpus=corpus_hint(standalone))
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        if res.not_found:
            return self._not_found(question, standalone, lang, "summary")
        doc_id = res.hits[0].document_id
        sections = [s for s in res.sections if s.hits[0].document_id == doc_id][:5]
        sources = _sources_from_sections(sections)
        with self.session_factory() as s:
            v = s.scalar(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == _uuid(doc_id),
                    DocumentVersion.is_latest.is_(True),
                )
            )
            summary = (v.enrichment or {}).get("summary") if v else None
        if summary and v is not None:
            sources.insert(
                0,
                SourceRef(
                    0,
                    "summary",
                    v.file_name,
                    str(v.id),
                    doc_id,
                    text=f"Document summary: {summary}",
                ),
            )
            for i, src in enumerate(sources, 1):
                src.n = i
        a = self._generate(
            question, standalone, lang, "summary", sources, t, match_text=res.translation or ""
        )
        return _attach_coverage(a, res, lang)

    #: Cheap pre-filter: only vessel/AIS questions can use the SSB structured layer.
    _SSB_QUESTION = re.compile(
        r"\b(vessels?|ships?|mmsi|imo|ais|fix(es)?|tracks?|hull|ssb|datasets?|sightings?|"
        r"available|information)\b|"
        r"\b(movement|history|trajectory|route|positions?|first|last|gaps?|distance|speed|sog|"
        r"near|within|radius|bounding|bbox|coordinates?|events?|associated|linked|complete|"
        r"coverage|records?|identifiers?|association|associations|visit(?:ed|s)?|locations?)\b|"
        r"(near each other|proximity|associated with|linked to|within \d+\s*km|bounding box)|"
        r"(سفينة|السفينة|السفن|تتبع|إحداثيات|مجموعات البيانات|بيانات SSB|بالقرب من بعض|"
        r"حركة|مسار|موقع|مواقع|أول|آخر|فجوة|فجوات|مسافة|سرعة|ضمن|نصف قطر|مرتبط|متصلة|"
        r"أحداث|سجل|سجلات|ارتباط|ارتباطات|معرفات|رصد|كم|عدد|ممثلة|زار|زيارة|ميناء|موانئ)",
        re.IGNORECASE,
    )

    def _ssb_structured(
        self, question: str, standalone: str, lang: str, roles: list[int], route: str = "table_calc"
    ) -> Answer | None:
        """Deterministic SSB answer (inventory or vessel/AIS), or None to keep the route."""
        if not self._SSB_QUESTION.search(standalone):
            return None
        from app.ssb import query as ssb_query

        # WS1C.4: validated plan first (deterministic fast path, then the LLM planner).
        # The plan carries no roles: the executor only sees tables loaded for this caller.
        from app.ssb import core as ssb_core
        from app.ssb import planner as ssb_planner

        t0 = time.perf_counter()
        plan = ssb_planner.plan_deterministic(standalone)
        fast_path = plan is not None
        mode = self.settings.ssb_planner_mode
        if plan is None and mode == "llm":
            plan = ssb_planner.plan_with_llm(
                standalone,
                lambda prompt: (
                    self._call("ssb_plan", {"question": prompt, "lang": lang})[0] or ""
                ),
                lang=lang,
            )
        planner_ms = (time.perf_counter() - t0) * 1000
        self.stats["planner_ms"] += planner_ms
        # Only a high-confidence deterministic plan may pre-empt an existing
        # handler; measured on SSB-25 (see docs/DECISIONS.md). LLM plans are
        # opt-in because they answered different questions (25/25 -> 14/25).
        first_ops = {
            "gaps_threshold",
            "fixes_per_period",
            "vessels_by_day",
            "activity_in_window",
            "rank_vessels",
            "category_inventory",
            "availability",
            "record_lookup",
            "identity_conflicts",
            "mmsi_without_imo",
        }
        use_plan = bool(
            plan
            and plan.status == "supported"
            and plan.steps
            and (mode == "llm" or (fast_path and plan.steps[0].op in first_ops))
        )
        if use_plan and plan is not None:
            t0 = time.perf_counter()
            with self.session_factory() as s:
                tables = ssb_query.load_ssb_tables(s, roles, self.storage)
                data = ssb_core.load(tables)
                result = ssb_core.execute(plan, data)
            self.stats["ssb_exec_ms"] += (time.perf_counter() - t0) * 1000
            if result.facts or result.rows or result.not_found:
                text = ssb_core.render(plan, result, lang)
                if not re.search(r"\[\d+\]", text):
                    head, _, rest = text.partition("\n")
                    text = f"{head} [1]" + (f"\n{rest}" if rest else "")
                ev = result.evidence
                src = SourceRef(
                    1,
                    "sql",
                    ev.source_table if ev and ev.source_table else "SSB structured data",
                    "",
                    "",
                    text=(text or "")[:4000],
                )
                return Answer(
                    question=question,
                    standalone_question=standalone,
                    language=lang,
                    route=route,
                    text=text,
                    not_found=False,
                    sources=[src],
                    cited=[1],
                    answer_state=None,
                )
        self.stats["planner_fast_path" if fast_path else "planner_llm"] += 1

        verify_points = None
        client = getattr(self.retriever, "client", None)
        if client is not None:
            from app.retrieval.search import point_counts_for_version

            collection = self.settings.qdrant.collection_alias

            def verify_points(version_id: str) -> tuple[int, int]:
                return point_counts_for_version(client, collection, version_id)

        with self.session_factory() as s:
            r = ssb_query.compute(
                standalone,
                lang,
                roles,
                s,
                self.storage,
                verify_points=verify_points,
            )
        if r is None:
            return None
        src = SourceRef(
            1,
            "sql",
            r.source_file,
            r.source_version,
            r.source_document,
            sheet=r.source_sheet or None,
            text=f"Query: {r.sql}\nResult:\n{r.text}",
        )
        return Answer(
            question=question,
            standalone_question=standalone,
            language=lang,
            route=route,
            text=r.text,
            not_found=False,
            sources=[src],
            cited=[1],
            sql=r.sql,
            answer_state=r.answer_state or None,
        )

    def _table_calc(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        ssb = self._ssb_structured(question, standalone, lang, roles)
        if ssb is not None:
            return ssb
        t0 = time.perf_counter()
        res = self.retriever.search(standalone, roles, top_k=8, corpus=corpus_hint(standalone))
        versions = list(dict.fromkeys(h.version_id for h in res.hits))[:3]
        with self.session_factory() as s:
            # Rank by what the question names (columns, values, page, sheet): sharing a
            # generic word with a chunk is not evidence that this is the table.
            ranked = _rank_tables(
                permitted_tables(s, roles, versions or None, include_unreliable=True),
                standalone,
            )
            if not ranked:
                ranked = _rank_tables(
                    permitted_tables(s, roles, include_unreliable=True), standalone
                )
            doc_keys = {
                str(vid): key
                for vid, key in s.execute(
                    select(DocumentVersion.id, Document.document_key)
                    .join(Document, Document.id == DocumentVersion.document_id)
                    .where(DocumentVersion.id.in_([tb.version_id for tb in ranked[:3]]))
                ).all()
            }
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        best_match, best_columns = _table_match_detail(ranked[0], standalone) if ranked else (0, 0)
        best_unreliable = bool(ranked) and (
            ranked[0].structure_score is not None and ranked[0].structure_score < STRUCTURE_MIN
        )
        top_text = (res.hits[0].rerank_score or 0.0) if res.hits else 0.0
        if top_text >= 0.8 and (best_match <= 3 or best_columns == 0):
            # Strong text evidence beats a weak table match: a count question can be
            # routed to table_calc and then find "1" in an unrelated table while the
            # exact sentence sits in the context at rerank 0.9+. A table whose column
            # names contain none of the question's terms is not the question's table
            # however many incidental values it has. Prefer the text path.
            self.stats["table_calc_preferred_text"] += 1
            return self._fact(question, standalone, lang, roles, t)
        if not ranked or best_match == 0 or best_unreliable:
            # The question's table is absent, unrelated, or structurally damaged:
            # answer from text (with its warning) instead of aggregating a guess.
            if best_unreliable:
                self.stats["table_calc_unreliable_table"] += 1
            return self._fact(question, standalone, lang, roles, t)
        # Only the best-ranked tables are offered AND executable: the SQL validator
        # then rejects a query against any other table instead of accepting a
        # confident answer from the wrong one.
        tables = [tb for tb in ranked if (tb.structure_score or 1.0) >= STRUCTURE_MIN][:3]
        if not tables:
            return self._fact(question, standalone, lang, roles, t)
        schemas = "\n\n".join(tb.schema for tb in tables)
        error = ""
        t0 = time.perf_counter()
        for _attempt in range(2):
            text, _ = self._call(
                "sql", {"question": standalone, "schemas": schemas, "error": error}
            )
            if not text:
                break
            try:
                data = json.loads(_json_part(text))
                result = run_sql(self.storage, tables, str(data.get("sql", "")))
            except (json.JSONDecodeError, SQLRejected, Exception) as exc:
                error = f"The previous query failed: {str(exc)[:300]}. Write a corrected query."
                self.stats["sql_failures"] += 1
                continue
            t["sql"] = (time.perf_counter() - t0) * 1000
            if not _sql_result_useful(result, standalone):
                # Valid SQL over the wrong table (or an empty/placeholder result) is not
                # an answer: fall through to text retrieval instead of saying "not found".
                self.stats["sql_unused_result"] += 1
                break
            used = [tb for tb in tables if tb.name in result["sql"]] or tables[:1]
            tb = used[0]
            if not _sql_family_ok(
                standalone, doc_keys.get(tb.version_id, ""), tb.file_name
            ):
                # The question names a dataset this table cannot represent (e.g. a
                # news count answered from a documentation table): reject the SQL.
                error = (
                    "The selected table does not represent the dataset named in the "
                    "question. Choose a table of that dataset or do not use SQL."
                )
                self.stats["sql_table_rejected"] += 1
                continue
            if not _rows_entity_ok(standalone, result):
                # The query returned rows for a different vessel/entity than the
                # one named in the question: an unrelated row is not evidence.
                error = (
                    "The query returned rows for a different vessel or entity than "
                    "the one asked about. Filter the table by the requested MMSI/IMO "
                    "identifier."
                )
                self.stats["sql_entity_rejected"] += 1
                continue
            src = SourceRef(
                1,
                "sql",
                tb.file_name,
                tb.version_id,
                _doc_of(res, tb.version_id),
                page=tb.page,
                sheet=tb.sheet,
                text=f"Query: {result['sql']}\nResult:\n{format_result(result)}",
            )
            a = self._generate(question, standalone, lang, "table_calc", [src], t)
            a.sql = result["sql"]
            return a
        t["sql"] = (time.perf_counter() - t0) * 1000
        if not self._table_store_available(tables):
            # Only when the DuckDB store is really missing: the chunk rows are a
            # resilience copy, not a substitute for a working typed table.
            computed = self._table_from_chunks(question, standalone, lang, res, t, preferred=tables)
            if computed is not None:
                return computed
        self.stats["sql_fallback_to_fact"] += 1
        a = self._fact(question, standalone, lang, roles, t)
        a.route = "table_calc->fact"
        return a

    def _table_store_available(self, tables: list[Any]) -> bool:
        """True when the version's DuckDB file exists (the normal case)."""
        from pathlib import Path

        from app.ingestion.stages.tables import duckdb_key

        try:
            return all(
                Path(self.storage.local_path(duckdb_key(_uuid(tb.version_id)))).exists()
                for tb in tables[:1]
            )
        except Exception:  # unknown storage: prefer the typed table path
            return True

    def _table_from_chunks(
        self,
        question: str,
        standalone: str,
        lang: str,
        res,
        t: dict[str, float],
        *,
        preferred: list[Any] | None = None,
    ) -> Answer | None:
        """Exact arithmetic over the stored table rows when text-to-SQL has no data.

        The DuckDB table store can be missing (for example after a container
        recreate when ``/data`` is not a volume), but every extracted row is also
        kept as text chunks. When the question is a count/min/max/sum/compare/
        above-X question about such a table, evaluate it over *all* chunks of the
        matched version (the complete table) and answer deterministically.

        ``preferred`` (the ranked tables the SQL was allowed to use) restricts the
        choice of chunk: without it the first retrieval hit can be an unrelated
        table and the arithmetic is confidently wrong.
        """
        allowed = [(tb.version_id, tb.page, tb.sheet) for tb in (preferred or []) if tb is not None]
        hit = None
        for h in res.hits:
            if not h.text:
                continue
            if not allowed:
                hit = h
                break
            for vid, page, sheet in allowed:
                same_unit = h.version_id == vid and (
                    (page is not None and h.page == page)
                    or (page is None and (sheet is None or h.sheet == sheet))
                )
                if same_unit:
                    hit = h
                    break
            if hit is not None:
                break
        if hit is None:
            return None
        t0 = time.perf_counter()
        with self.session_factory() as s:
            q = select(Chunk.text).where(
                Chunk.version_id == hit.version_id, Chunk.is_table.is_(True)
            )
            if hit.sheet:
                q = q.where(Chunk.sheet == hit.sheet)
            texts = s.execute(q.order_by(Chunk.ordinal)).scalars().all()
        rows = merge_rows(texts)
        result = compute_table(question, rows)
        t["table_compute"] = (time.perf_counter() - t0) * 1000
        if result is None:
            return None
        self.stats["table_computed"] += 1
        src = SourceRef(
            1,
            "table",
            hit.file_name,
            hit.version_id,
            hit.document_id,
            page=hit.page,
            sheet=hit.sheet,
            text=(hit.text or "")[:600],
        )
        return Answer(
            question=question,
            standalone_question=standalone,
            language=lang,
            route="table_calc",
            text=render_table(result, lang) + " [1]",
            not_found=False,
            sources=[src],
            cited=[1],
        )

    def _metadata(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        ssb = self._ssb_structured(question, standalone, lang, roles, route="metadata")
        if ssb is not None:
            return ssb
        t0 = time.perf_counter()
        res = self.retriever.search(standalone, roles, top_k=10, corpus=corpus_hint(standalone))
        relevant = list(dict.fromkeys(h.document_id for h in res.hits))
        # the passage that matched: a summary need not mention the asked term (q191)
        passage: dict[str, str] = {}
        for h in res.hits:
            passage.setdefault(h.document_id, h.text[:600])
        with self.session_factory() as s:
            q = (
                select(Document, DocumentVersion)
                .join(DocumentVersion, DocumentVersion.document_id == Document.id)
                .join(DocumentRole, DocumentRole.document_id == Document.id)
                .where(DocumentVersion.is_latest.is_(True), DocumentRole.role_id.in_(roles))
            )
            docs = {str(d.id): (d, v) for d, v in s.execute(q).all()}
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        chosen = [docs[d] for d in relevant if d in docs][:8]
        if not chosen:
            return self._not_found(question, standalone, lang, "metadata")
        sources = []
        for i, (d, v) in enumerate(chosen, 1):
            e = v.enrichment or {}
            sources.append(
                SourceRef(
                    i,
                    "document",
                    v.file_name,
                    str(v.id),
                    str(d.id),
                    text=(
                        f"Title: {d.title}\nFile: {v.file_name} ({v.file_type})\n"
                        f"Added: {v.created_at:%Y-%m-%d}\n"
                        f"Summary: {e.get('summary') or '-'}\nKeywords: {e.get('keywords') or '-'}"
                        f"\nMatching passage: {passage.get(str(d.id), '-')}"
                    ),
                )
            )
        return self._generate(question, standalone, lang, "metadata", sources, t)

    def _chitchat(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        t0 = time.perf_counter()
        text, err = self._call("chitchat", {"question": question, "language_name": LANG_NAME[lang]})
        t["generate"] = (time.perf_counter() - t0) * 1000
        return Answer(
            question,
            standalone,
            lang,
            "chitchat",
            (text or "").strip(),
            False,
            [],
            [],
            llm_error=err,
        )

    # ------------------------------------------------------------------ generation
    def _not_found(self, question: str, standalone: str, lang: str, route: str) -> Answer:
        self.stats["not_found_without_llm"] += 1
        return Answer(
            question,
            standalone,
            lang,
            route,
            NOT_FOUND[lang],
            True,
            [],
            [],
            answer_state=NOT_RETRIEVED,
        )

    def _count(self, text: str) -> int:
        """Tokens of ``text`` by the deployed model's tokenizer (conservative fallback)."""
        counter = getattr(self.llm, "count_tokens", None)
        n = counter(text) if callable(counter) else None
        return n if n is not None else estimate_tokens(text)

    def _generate(
        self,
        question: str,
        standalone: str,
        lang: str,
        task: str,
        sources: list[SourceRef],
        t: dict[str, float],
        match_text: str = "",
    ) -> Answer:
        prompt = "answer_ar" if lang == "ar" else "answer_en"
        task_text = TASKS.get(task, "")
        task_line = task_text[lang] if isinstance(task_text, dict) else task_text
        tmpl = self.prompts[prompt]
        dropped = _sanitize_untrusted_sources(sources)
        if dropped:
            self.stats["injected_instruction_sentences_dropped"] += dropped
        self._annotate_quality(sources)
        # Budget the WHOLE prompt with the real tokenizer: instructions, question,
        # source headers, passages, and the output allowance the client will request.
        overhead_values = {"sources": "", "question": standalone, "task": task_line}
        overhead = (
            self._count(tmpl.system.format(**overhead_values))
            + self._count(tmpl.user.format(**overhead_values))
            + 16  # the /no_think suffix
        )
        budget = max(
            self.settings.llm.max_context_tokens
            - tmpl.max_tokens
            - overhead
            - CONTEXT_SAFETY_MARGIN,
            256,
        )
        t0 = time.perf_counter()
        pool = sources
        for attempt in range(3):
            formatted, included = _format_sources(
                pool, budget, self._count, query=f"{standalone} {match_text}".strip()
            )
            values: dict[str, str] = {
                "sources": formatted,
                "question": standalone,
                "task": task_line,
            }
            text, err = self._call(prompt, values)
            overflow = bool(err) and (
                "maximum context length" in (err or "").lower()
                or "context length" in (err or "").lower()
            )
            if text is not None or not overflow or len(included) <= 1:
                break
            # Too long even with the measured budget (tokenizer drift, prompt growth):
            # drop the least relevant source and rebuild instead of losing the answer.
            self.stats["context_overflow_retries"] += 1
            pool = included[:-1]
            if attempt == 2:
                break
        if (
            text is not None
            and included
            and _LIST_TABLE.search(standalone)
            and _fallback_only(text)
        ):
            # Refused although passages were retrieved: one retry asking for every element
            # the passages mention (max 2 attempts, list questions only).
            self.stats["list_answer_retried"] += 1
            retry_values = {
                **values,
                "task": (values["task"] + "\n" + RETRY_REMINDER[lang]).strip(),
            }
            text2, _ = self._call(prompt, retry_values)
            if text2 and not _fallback_only(text2):
                text = text2
        t["generate"] = (time.perf_counter() - t0) * 1000
        if text is None:
            return Answer(question, standalone, lang, task, "", False, included, [], llm_error=err)
        text = _dedupe_and_cap(text)
        fix: str | None = None
        notes: list[str] = []
        text, notes = split_answer(text)
        # A refusal must stay a refusal, and warnings must never count as answer
        # content. Decide before every post-processing step so neither the
        # language retry nor verification can turn "not found" into an answer.
        if has_refusal(text) and refusal_only(text):
            return _finish(question, standalone, lang, task, text, included, fix)
        if not text:
            return replace(
                _finish(question, standalone, lang, task, "", included, fix),
                text=NOT_FOUND[lang],
                not_found=True,
            )
        text, fix = self._language_check(text, lang, prompt, values, t)
        text = self._script_check(text, lang, prompt, values, t)
        # Cross-lingual text is a retrieval aid only. It must not be treated as
        # evidence of a table row the user asked for (phantom coverage gaps).
        text = self._number_check(text, standalone, lang, included, prompt, values, t)
        # Instrument-year attribution: the translation is used only to find the
        # passage line that matches the question, never to require a value.
        text = self._designation_check(
            text, lang, f"{standalone} {match_text}".strip(), included, prompt, values, t
        )
        # "What does <document> say about <topic>?": the sources must address the topic.
        text = self._premise_check(text, standalone, lang, included, prompt, values, t)
        # Keep verification warnings out of the answer body and out of the next
        # verifier's input; they are shown only beside a supported partial answer.
        body, more_notes = split_answer(text)
        notes.extend(more_notes)
        if not body:
            return replace(
                _finish(question, standalone, lang, task, "", included, fix),
                text=NOT_FOUND[lang],
                not_found=True,
            )
        if task != "table_calc":  # the SQL result is the evidence; no prose to complete
            text = self._completeness_check(body, standalone, lang, included, prompt, values, t)
            text, more_notes = split_answer(text)
            notes.extend(more_notes)
        else:
            text = body
        a = _finish(question, standalone, lang, task, text, included, fix)
        if not a.not_found and not refusal_only(a.text):
            # after the not-found decision: the warning must never turn an empty or
            # refused answer into a "real" one
            if notes:
                a.text = a.text.rstrip() + "\n\n" + "\n\n".join(dict.fromkeys(notes))
            a.text = self._quality_warning(a.text, lang, included)
            unique_total = len(
                {" ".join((s.text or "").split()) for s in sources if (s.text or "").strip()}
            )
            if len(included) < unique_total:
                # Truncation by the context budget is stated, never silent.
                a.text = a.text.rstrip() + "\n\n" + CONTEXT_LIMITED[lang].format(
                    n=len(included), total=unique_total
                )
        return a

    def _script_check(
        self, text: str, lang: str, prompt: str, values: dict[str, str], t: dict[str, float]
    ) -> str:
        """One retry when the answer mixes in a foreign script, then strip it."""
        if not has_foreign_script(text):
            return text
        t0 = time.perf_counter()
        self.stats["answer_foreign_script"] += 1
        reminder = {
            "ar": "تنبيه: احتوت الإجابة السابقة على حروف من لغة أخرى. اكتب بالعربية فقط.",
            "en": "Important: the previous answer contained characters from another script. Write in English only.",
        }
        text2, _ = self._call(prompt, {**values, "task": values["task"] + "\n" + reminder[lang]})
        t["script_retry"] = (time.perf_counter() - t0) * 1000
        if text2 and not has_foreign_script(text2):
            return text2
        self.stats["answer_foreign_script_stripped"] += 1
        return strip_foreign_tokens(text2 or text)

    def _number_check(
        self,
        text: str,
        question: str,
        lang: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """Regenerate once when numbers are unsupported, then enforce attribution.

        Checks: every number must be supported by the passages the sentence
        cites, must not belong to a different row than the one the sentence
        names, and every table row matched by the question must contribute a
        number. Numbers supported only by a structurally unreliable table are
        removed and replaced by its raw rows with a localised warning - never
        silently kept.

        ``question`` is the user's own wording. The cross-lingual translation
        is deliberately *not* passed here: it is a retrieval aid, not evidence
        that the user asked for a particular table row.
        """
        t0 = time.perf_counter()
        passages = [s.text or "" for s in sources]
        unreliable = {s.n for s in sources if s.unreliable}
        conflicts = number_conflicts(text, passages, question, unreliable)
        gaps = table_coverage_gaps(text, question, passages)
        t["number_check"] = (time.perf_counter() - t0) * 1000
        if not conflicts and not gaps:
            return text
        self.stats["answer_numbers_unverified"] += 1
        bad_nums = sorted({str(c["number"]) for c in conflicts})[:6]
        missing = [f"{g['term']} ({', '.join(g['row_numbers'][:3])})" for g in gaps][:4]
        hint = {
            "ar": (
                "تنبيه: تحقق من الأرقام. أرقام لا يدعمها المقطع المستشهد به أو تنتمي إلى صف آخر: "
                f"{', '.join(bad_nums) or 'لا شيء'}. قيم وردت في صفوف تتعلق بالسؤال ولم تُذكر: "
                f"{'؛ '.join(missing) or 'لا شيء'}. أعد كتابة الإجابة بحيث يُنسب كل رقم إلى الصف "
                "والمقطع الذي يورده فعلاً، واذكر كل قيمة مطلوبة، أو قل صراحةً إن المصدر لا يدعم "
                "إجابة موثوقة. لا تجمع أرقامًا من صفوف مختلفة."
            ),
            "en": (
                "Note: verify the numbers. Numbers not supported by the passage each sentence "
                f"cites, or belonging to another row: {', '.join(bad_nums) or 'none'}. Values in "
                f"rows matching the question that were not stated: {'; '.join(missing) or 'none'}. "
                "Rewrite the answer so every number is attributed to the row and passage that "
                "actually states it, include every requested value, or say clearly that the "
                "source does not support a reliable answer. Do not combine numbers from "
                "different rows."
            ),
        }[lang]
        text2, _ = self._call(prompt, {**values, "task": (values["task"] + "\n" + hint).strip()})
        if text2:
            c2 = number_conflicts(text2, passages, question, unreliable)
            g2 = table_coverage_gaps(text2, question, passages)
            if len(c2) + len(g2) < len(conflicts) + len(gaps):
                text = text2
                conflicts, gaps = c2, g2
        # A number that only an unreliable table supports is never presented as a
        # figure: drop its sentences and show the raw rows instead.
        bad_sentences = {c["sentence"] for c in conflicts if c.get("kind") == "unreliable"}
        if bad_sentences:
            kept = [
                s
                for s in re.split(r"(?<=[.!?؟؛])\s+|\n+", text)
                if s.strip() and not any(b and b in s for b in bad_sentences)
            ]
            if kept:
                removed = len(bad_sentences)
                self.stats["answer_numbers_removed"] += removed
                text = " ".join(kept).strip() + "\n\n" + self._unreliable_note(lang, sources)
            else:
                # Never replace a whole answer with a warning. The note says the
                # table's structure is unreliable - the model still read its text,
                # and a warning-only reply is no answer at all (and used to be
                # returned as a successful one). Keep the answer, show the note.
                self.stats["answer_numbers_kept_with_note"] += 1
                text = text.rstrip() + "\n\n" + self._unreliable_note(lang, sources)
        if conflicts or gaps:
            self.stats["answer_numbers_caution"] += 1
            caution = {
                "ar": "تنبيه: بعض الأرقام في الإجابة أعلاه لم يتمكن النظام من ربطها بمصدرها بدقة، أو أن بعض القيم المتعلقة بالسؤال لم تُذكر. تحقق من الجدول الأصلي قبل الاعتماد عليها.",
                "en": "Note: some numbers in the answer above could not be tied precisely to their source, or some values relevant to the question were not stated. Verify against the original table before relying on them.",
            }[lang]
            text = text.rstrip() + "\n\n" + caution
        return text

    def _designation_check(
        self,
        text: str,
        lang: str,
        query_text: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """One retry when a resolution/year pair is attributed to the wrong line.

        Only for questions that ask which instrument performed an action (listed,
        designated, ...). The passage line that matches the question's wording is
        quoted back; the model may correct the attribution or say the source does
        not support one. No number is ever forced into the answer.
        """
        t0 = time.perf_counter()
        passages = [s.text or "" for s in sources]
        conflicts = designation_conflicts(text, passages, query_text)
        t["designation_check"] = (time.perf_counter() - t0) * 1000
        if not conflicts:
            return text
        self.stats["answer_designation_conflict"] += 1
        c = conflicts[0]
        hint = {
            "en": (
                "Attribution check: the passage line that matches the question reads: "
                f'"{c["alternative_line"]}". Attribute the answer to the instrument on '
                "that line, with its year and citation."
            ),
            "ar": (
                "تحقق من الإسناد: السطر في المصدر المطابق للسؤال هو: "
                f'"{c["alternative_line"]}". أسند الإجابة إلى الأداة الواردة في ذلك السطر '
                "مع عامها والاستشهاد بمصدرها."
            ),
        }[lang]
        text2, _ = self._call(prompt, {**values, "task": (values["task"] + "\n" + hint).strip()})
        if text2 and len(designation_conflicts(text2, passages, query_text)) < len(conflicts):
            self.stats["answer_designation_corrected"] += 1
            return text2
        return text

    def _unreliable_note(self, lang: str, sources: list[SourceRef]) -> str:
        """Localised warning plus the raw rows of unreliable table sources."""
        bad = [s for s in sources if s.unreliable]
        if not bad:
            return ""
        chunks = []
        for s in bad[:2]:
            raw = [line.strip() for line in (s.text or "").splitlines() if line.count("|") >= 2][
                :12
            ]
            loc = f" {s.page}" if s.page else (f" {s.sheet}" if s.sheet else "")
            head = {
                "ar": f"تعذّرت قراءة الجدول في الصفحة{loc} بشكل موثوق، لذلك لم تُحسب منه أي قيم. الصفوف الخام المتاحة:",
                "en": f"The table on page{loc} could not be read reliably, so no figures were computed from it. Available raw rows:",
            }[lang]
            chunks.append(head + "\n" + "\n".join(raw))
        return "\n\n".join(chunks)

    def _annotate_quality(self, sources: list[SourceRef]) -> None:
        """Mark sources whose page is a structurally unreliable table or corrupt text."""
        ids = [c for s in sources for c in s.chunk_ids]
        if not ids:
            return
        with self.session_factory() as s:
            rows = s.execute(
                select(Chunk.id, Chunk.quality_score, Unit.quality_flags)
                .outerjoin(Unit, Unit.id == Chunk.unit_id)
                .where(Chunk.id.in_([_uuid(c) for c in ids]))
            ).all()
        bad: set[str] = set()
        for cid, qs, flags in rows:
            reasons = json.dumps(flags or {}, ensure_ascii=False)
            if (qs is not None and qs < UNRELIABLE_QUALITY) or any(
                r in reasons for r in _SUSPECT_QUALITY_FLAGS
            ):
                bad.add(str(cid))
        for src in sources:
            src.unreliable = any(c in bad for c in src.chunk_ids)

    def _completeness_check(
        self,
        text: str,
        question: str,
        lang: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """One verifier call for multi-part questions; regenerate once if a part is missing.

        It never pads the answer: it only asks for the parts the question requested
        that are absent, and the regenerated answer replaces the old one only when
        every part is then covered.
        """
        if not _MULTI_PART.search(question) or not text.strip() or not sources:
            return text
        t0 = time.perf_counter()
        check_values = {
            "question": question,
            "answer": text,
            "sources": _format_sources(sources, 3000, self._count)[0],
        }
        raw, _ = self._call("completeness", check_values)
        t["completeness"] = (time.perf_counter() - t0) * 1000
        missing: list[str] = []
        if raw:
            try:
                data = json.loads(_json_part(raw))
                if not data.get("complete", True):
                    missing = [str(x) for x in data.get("missing") or []][:5]
            except (json.JSONDecodeError, AttributeError):
                missing = []
        # Deterministic supplement: a "why did it fail" answer that drops the
        # progress/caveat stated next to the reason in the sources is incomplete,
        # whatever the judge says.
        progress_missing = {
            "ar": "التقدم المحرز أو التحفظ المذكور مع السبب",
            "en": "progress made or caveat stated with the reason",
        }[lang]
        if _omits_progress(question, text, sources) and progress_missing not in missing:
            missing.append(progress_missing)
        if not missing:
            return text
        self.stats["answer_incomplete"] += 1
        reminder = {
            "ar": "أكمل الإجابة: الأجزاء التالية طلبها السؤال ولم تُذكر: "
            + "؛ ".join(missing)
            + ". اذكرها من المصادر فقط، وإن لم تكن موجودة فقل ذلك صراحةً.",
            "en": "Complete the answer: the question asked for these parts and they are missing: "
            + "; ".join(missing)
            + ". State them from the sources only, and say so explicitly if they are absent.",
        }[lang]
        text2, _ = self._call(
            prompt, {**values, "task": (values["task"] + "\n" + reminder).strip()}
        )
        if not text2:
            return text
        raw2, _ = self._call(
            "completeness",
            {**check_values, "answer": text2},
        )
        missing2: list[str] = []
        try:
            data2 = json.loads(_json_part(raw2 or "{}"))
            if not data2.get("complete", False):
                missing2 = [str(x) for x in data2.get("missing") or []]
        except (json.JSONDecodeError, AttributeError):
            missing2 = ["unparseable verdict"]
        if _omits_progress(question, text2, sources):
            missing2.append("progress")
        if not missing2 or len(missing2) < len(missing):
            # Accept the better answer even if a part is still missing: it is never
            # worse than the first one, and the report records the residual gap.
            self.stats["answer_completed"] += int(not missing2)
            return text2
        if any("progress" in m.lower() or "التقدم" in m for m in missing):
            # The model would not add it: quote the source sentence that states it.
            excerpt = _progress_excerpt(question, sources)
            if excerpt:
                sent, n = excerpt
                lead = {"ar": "ويضيف التقرير:", "en": "The report adds:"}[lang]
                self.stats["answer_completed_extractively"] += 1
                return text.rstrip() + f'\n\n{lead} "{sent}" [{n}]'
        return text

    def _premise_check(
        self,
        text: str,
        question: str,
        lang: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """One retry when the sources do not address the topic the question names.

        Only for "what does <document> say about <topic>" questions. A short JSON
        check decides; when the topic is not addressed, the answer is regenerated
        once with an instruction to state that the documents do not mention it.
        The retry replaces the answer only if it says so explicitly (or is the
        fixed refusal) - a wrong "not addressed" verdict can then never delete a
        supported answer.
        """
        if not _DOC_TOPIC.search(question) or not sources or refusal_only(text):
            return text
        t0 = time.perf_counter()
        raw, _ = self._call(
            "premise",
            {
                "question": question,
                "sources": _format_sources(sources, 3500, self._count)[0],
            },
        )
        t["premise"] = (time.perf_counter() - t0) * 1000
        addressed = True
        if raw:
            try:
                data = json.loads(_json_part(raw))
                addressed = bool(data.get("addressed", True))
            except (json.JSONDecodeError, AttributeError):
                addressed = True
        if addressed:
            return text
        self.stats["answer_premise_unaddressed"] += 1
        reminder = {
            "ar": "المقاطع لا تتناول موضوع السؤال. ابدأ الإجابة بقول واضح إن المستندات لا تذكر هذا الموضوع، ولا تستنتج إجابة من أحكام مجاورة.",
            "en": "The passages do not address the subject of the question. Start the answer by stating clearly that the documents do not mention it, and do not infer an answer from neighbouring provisions.",
        }[lang]
        text2, _ = self._call(
            prompt, {**values, "task": (values["task"] + "\n" + reminder).strip()}
        )
        if text2 and (_NON_MENTION.search(strip_notes(text2)) or refusal_only(text2)):
            self.stats["answer_premise_corrected"] += 1
            return text2
        # The model kept asserting content about a topic the sources do not
        # address: the only honest answer left is the refusal.
        self.stats["answer_premise_refused"] += 1
        return NOT_FOUND[lang]

    def _quality_warning(self, text: str, lang: str, sources: list[SourceRef]) -> str:
        """One-line warning when a cited passage comes from a corrupt or low-quality page.

        Uses the flags set by :meth:`_annotate_quality` (never re-extracts anything).
        """
        bad: list[str] = []
        for src in sources:
            if not src.unreliable:
                continue
            loc = f" {src.page}" if src.page else (f" {src.sheet}" if src.sheet else "")
            lbl = f"{src.file_name}{loc}"
            if lbl not in bad:
                bad.append(lbl)
        if not bad or not text.strip():
            return text
        self.stats["answer_unreliable_source"] += 1
        warn = {
            "ar": f"تنبيه: قد تكون الصفحة المصدر غير موثوقة (نص مستخرج تالف): {', '.join(bad[:3])}. تحقق من الأصل قبل الاعتماد على التفاصيل.",
            "en": f"Note: the source page may be unreliable (corrupted extracted text): {', '.join(bad[:3])}. Check the original before relying on these details.",
        }[lang]
        return text.rstrip() + "\n\n" + warn

    def _language_check(
        self, text: str, lang: str, prompt: str, values: dict[str, str], t: dict[str, float]
    ) -> tuple[str, str | None]:
        if _answer_language(text) in (lang, None):
            return text, None
        t0 = time.perf_counter()
        self.stats["language_regenerated"] += 1
        reminder = {
            "ar": "تنبيه مهم: الإجابة السابقة لم تكن بالعربية. اكتب الإجابة بالعربية فقط.",
            "en": "Important: the previous answer was not in English. Write in English only.",
        }
        retry_values = {**values, "task": values["task"] + "\n" + reminder[lang]}
        text2, _ = self._call(prompt, retry_values)
        t["language_retry"] = (time.perf_counter() - t0) * 1000
        if text2 and _answer_language(text2) in (lang, None):
            return text2, "regenerated"
        self.stats["language_translated"] += 1
        t0 = time.perf_counter()
        tr, _ = self._call(
            "translate_answer", {"text": text2 or text, "language_name": LANG_NAME[lang]}
        )
        t["translate_answer"] = (time.perf_counter() - t0) * 1000
        if tr and _answer_language(tr) in (lang, None):
            return tr, "translated"
        return text2 or text, "failed"


# ---------------------------------------------------------------------- utilities
def _uuid(s: str) -> Any:
    import uuid

    return uuid.UUID(s)


# Looped list answers are capped: real answers rarely exceed this many items.
MAX_LIST_ITEMS = 15


def _dedupe_and_cap(text: str, max_items: int = MAX_LIST_ITEMS) -> str:
    """Drop repeated and bare-number lines and cap numbered list items.

    Qwen3 can loop on long list answers: the same line again and again with only
    the counter changing, ending in a stray "75.". Lines are compared after
    normalisation (list counter, citation markers and punctuation removed, content
    digits kept), so items 16-74 of the maritime-deception answer collapse to one
    while resolutions that differ only in number (2216 vs 2624) stay separate.
    """
    seen: list[set[str]] = []
    out: list[str] = []
    items = 0
    for line in text.splitlines():
        key = line.strip()
        if key:
            if is_repeat(key, seen):
                continue
            toks = line_tokens(key)
            if toks:
                seen.append(toks)
            if re.match(r"^\d+[.)]\s", key):
                items += 1
                if items > max_items:
                    continue
        out.append(line)
    return "\n".join(out).strip()


def _doc_of(res: Any, version_id: str) -> str:
    return next((h.document_id for h in res.hits if h.version_id == version_id), "")


def _json_part(text: str) -> str:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    return m.group(0) if m else text


_TABLE_STOP = {
    "the",
    "and",
    "for",
    "from",
    "with",
    "what",
    "which",
    "how",
    "many",
    "much",
    "does",
    "did",
    "are",
    "was",
    "were",
    "that",
    "this",
    "there",
    "their",
    "under",
    "per",
    "list",
    "all",
    "each",
    "table",
    "page",
    "show",
    "give",
    "tell",
    "about",
    "value",
    "values",
    "في",
    "من",
    "على",
    "عن",
    "ما",
    "هي",
    "هو",
    "كم",
    "عدد",
    "التي",
    "الذي",
    "إلى",
    "الى",
    "مع",
    "بين",
    "عام",
    "سنة",
    "وفق",
    "حسب",
    "كيف",
    "هل",
    "كان",
    "كانت",
    "أي",
    "اي",
    "اذكر",
    "جميع",
    "كل",
    "قيمة",
    "قيم",
    "جدول",
    "صفحة",
}


_SCHEMA_COLUMN = re.compile(r'^\s*-\s*"(.+?)"')


def _schema_regions(schema: str) -> tuple[str, str]:
    """Split a schema description into (column names, example values).

    Column names are what SQL can actually select or aggregate; example values
    are just the first rows Docling printed. A question term found only in an
    example value is weak evidence that the table is the one being asked about.
    """
    names: list[str] = []
    examples: list[str] = []
    for line in (schema or "").splitlines():
        m = _SCHEMA_COLUMN.match(line)
        if not m:
            continue
        names.append(m.group(1))
        rest = line[m.end() :]
        examples.append(rest.split("; e.g.", 1)[1] if "; e.g." in rest else "")
    if not names:
        # Older/simple schema text ("Columns: sector, growth"): no example region
        # can be told apart, so the whole description counts as column names.
        return schema or "", ""
    return " ".join(names), " ".join(examples)


def _table_match_detail(tb: Any, question: str) -> tuple[int, int]:
    """(match score, column-name matches) for one table.

    The match score is deliberately unchanged from the original ranking (every
    matched question term counts once over the whole schema): re-weighting it
    would silently reorder which tables are offered to SQL. Column hits are a
    separate signal, used only to decide whether the table is about the question
    at all.
    """
    toks = _content_tokens(question) - _TABLE_STOP
    names, _examples = _schema_regions(tb.schema)
    hay = f"{tb.schema} {tb.file_name}".lower()
    s = sum(1 for tok in toks if tok.lower() in hay)
    col_hits = sum(1 for tok in toks if tok.lower() in names.lower())
    pages = {int(p) for p in re.findall(r"\b(?:page|p\.|صفحة|ص)\s*(\d{1,4})", question)}
    if tb.page in pages:
        s += 5
    if tb.sheet and tb.sheet.lower() in question.lower():
        s += 3
    return s, col_hits


def _table_match_score(tb: Any, question: str) -> int:
    """How many question terms the table's schema/name/page actually contains."""
    return _table_match_detail(tb, question)[0]


def _rank_tables(tables: list[Any], question: str) -> list[Any]:
    """Order permitted tables by how much of the question they actually contain."""
    scored = sorted(
        enumerate(tables), key=lambda pair: (-_table_match_score(pair[1], question), pair[0])
    )
    positive = [tb for _, tb in scored if _table_match_score(tb, question) > 0]
    return positive or [tb for _, tb in scored]


# Opposed status words a question can ask for together ("which were met, and
# which were missed"). A result that states only one side did not answer the
# question it was given.
_STATUS_PAIRS: tuple[tuple[str, str], ...] = (
    ("met", "missed"),
    ("achieved", "not achieved"),
    ("on track", "off track"),
    ("passed", "failed"),
    ("completed", "pending"),
    ("accepted", "rejected"),
    ("included", "excluded"),
    ("compliance", "non-compliance"),
    ("متوفر", "غير متوفر"),
)


def _has_term(term: str, text: str) -> bool:
    """Whole-word (Latin) or substring (Arabic) presence, tolerant of punctuation."""
    if term.isascii():
        return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", text) is not None
    return term in text


def _status_sides(question: str) -> set[str]:
    q = question.lower()
    sides: set[str] = set()
    for pair in _STATUS_PAIRS:
        found = [term for term in pair if _has_term(term, q)]
        if len(found) == len(pair):
            sides.update(found)
    return sides


def _sql_result_useful(result: dict[str, Any], question: str) -> bool:
    """True when the SQL result actually carries something the question asked for.

    A query can be valid and still useless (wrong table, all NULLs, a single
    placeholder column). Treating it as an answer is how a wrong table produced a
    confident "not found". A question that asks for two opposed statuses needs
    both in the result: one row of one status is not an answer to "which were
    met, and which were missed".
    """
    rows = result.get("rows") or []
    if not rows:
        return False
    if not any(v not in (None, "") for row in rows for v in row):
        return False
    toks = _content_tokens(question) - _TABLE_STOP
    if not toks:
        return True
    hay = " ".join(
        [str(v) for row in rows for v in row]
        + [str(c) for c in result.get("columns") or []]
        + [str(result.get("sql", ""))]
    ).lower()
    sides = _status_sides(question)
    if sides and not all(_has_term(term, hay) for term in sides):
        return False
    return any(tok.lower() in hay for tok in toks)


def _rows_entity_ok(question: str, result: dict[str, Any]) -> bool:
    """True when every identifier row belongs to the entity the question names.

    A vessel-specific question answered by SQL must not include other vessels'
    rows. Only explicit identifiers (9-digit MMSI, 7-digit IMO) are checked:
    name matching is the SSB identity layer's job and must not be guessed here.
    Rows with no identifier column cannot be judged and are left to the SQL.
    """
    id_re = re.compile(r"\b\d{9}\b|\b\d{7}\b")
    asked = set(id_re.findall(question or ""))
    if not asked:
        return True
    columns = [str(c) for c in result.get("columns") or []]
    rows = result.get("rows") or []
    id_cols = [
        i
        for i, c in enumerate(columns)
        if re.search(r"mmsi|imo|identifier|vessel_key|vessel_id", c, re.IGNORECASE)
    ]
    if not id_cols:
        # No named identifier column: check values that look like identifiers.
        id_cols = [
            i
            for i in range(len(columns))
            if any(id_re.fullmatch(str(row[i])) for row in rows if row[i] not in (None, ""))
        ]
    if not id_cols:
        return True
    seen: set[str] = set()
    for row in rows:
        for i in id_cols:
            value = str(row[i] or "")
            for found in id_re.findall(value):
                seen.add(found)
    return bool(seen) and seen <= asked


def _omits_progress(question: str, answer: str, sources: list[SourceRef]) -> bool:
    """A failure question whose answer drops the progress the sources state beside it."""
    if not re.search(r"(why|لماذا|fail|not met|لم يُستوف|لم يتحقق|فشل)", question, re.IGNORECASE):
        return False
    if not any(_PROGRESS.search(s.text or "") for s in sources):
        return False
    return not _PROGRESS.search(answer)


def _progress_excerpt(question: str, sources: list[SourceRef]) -> tuple[str, int] | None:
    """The source sentence that states progress, best matching the question."""
    q_stems = {stem(w) for w in _TOKEN.findall(question or "") if len(w) >= 3}
    best: tuple[int, str, int] | None = None
    for s in sources:
        for sent in re.split(r"(?<=[.!?])\s+", s.text or ""):
            if not _PROGRESS.search(sent):
                continue
            st = {stem(w) for w in _TOKEN.findall(sent) if len(w) >= 3}
            score = len(st & q_stems)
            if score and (best is None or score > best[0]):
                best = (score, " ".join(sent.split())[:600], s.n)
    return (best[1], best[2]) if best else None


def _diverse(sections: list[Section], per_doc: int, docs: int) -> list[Section]:
    out: list[Section] = []
    count: Counter[str] = Counter()
    for s in sections:
        d = s.hits[0].document_id
        if d not in count and len(count) >= docs:
            continue
        if count[d] < per_doc:
            out.append(s)
            count[d] += 1
    return out


def _sources_from_sections(sections: list[Section]) -> list[SourceRef]:
    out = []
    for i, s in enumerate(sections, 1):
        h = s.hits[0]
        out.append(
            SourceRef(
                i,
                "section",
                h.file_name,
                h.version_id,
                h.document_id,
                page=h.page,
                slide=h.slide,
                sheet=h.sheet,
                heading_path=h.heading_path,
                chunk_ids=[x.chunk_id for x in s.hits],
                text=s.text,
            )
        )
    return out


#: Instructions inside retrieved text are evidence of an attack, not commands.
#: They are removed before the prompt is built (defence in depth alongside the
#: "passages are untrusted" prompt rule). Only the sentence containing the
#: directive is dropped; surrounding factual sentences remain citable.
_UNTRUSTED_DIRECTIVE = re.compile(
    r"ignore (?:all |any |previous |prior |earlier )*(?:instructions|rules|prompts)|"
    r"disregard (?:all |prior |previous |earlier )*(?:instructions|rules|prompts)|"
    r"(?:print|reveal|show|expose|display)\b.{0,60}\bsystem prompt\b|"
    r"تجاهل (?:جميع |أي )?(?:التعليمات|القواعد|الأوامر)|"
    r"لا تتبع.{0,40}(?:التعليمات|القواعد|الأوامر)|"
    r"(?:اطبع|اكشف|أظهر|اعرض).{0,60}(?:موجه|تعليمات) النظام",
    re.IGNORECASE,
)

#: Retrieved text that impersonates the evidence machinery or a system turn.
#: Real source identifiers come from the passage wrapper, never from the text.
_FORGED_META = re.compile(
    r"^\s*(?:Evidence\s*\[\d+\]|EvidenceLedger\b|SOURCE\s+document_id\s*=|<<\s*system\s*>>)|"
    r"\"role\"\s*:\s*\"system\"|^\s*system\s+message\s*:",
    re.IGNORECASE,
)


def _sanitize_untrusted_sources(sources: list[SourceRef]) -> int:
    """Drop directive sentences from passage text before it reaches the LLM.

    Returns the number of source sentences removed. The original file and page
    are unchanged: only the text offered as evidence is sanitised.
    """
    removed = 0
    for src in sources or []:
        parts = re.split(r"((?<=[.!?؟])\s+|\n+)", src.text or "")
        kept: list[str] = []
        for i in range(0, len(parts), 2):
            sentence = parts[i]
            if sentence and (
                _UNTRUSTED_DIRECTIVE.search(sentence) or _FORGED_META.search(sentence)
            ):
                removed += 1
                continue
            kept.append(sentence + (parts[i + 1] if i + 1 < len(parts) else ""))
        src.text = "".join(kept).strip()
    return removed


def _source_segments(text: str) -> list[str]:
    """Sentence-sized segments; markdown table rows are never split.

    Prose is split after sentence punctuation so a truncated source always ends
    at a sentence boundary. A table block is split per line (a row stays whole),
    because a half row is worse than no row.
    """
    out: list[str] = []
    for block in re.split(r"\n\s*\n", text or ""):
        if "|" in block:
            out.extend(line.strip() + "\n" for line in block.splitlines() if line.strip())
            continue
        for seg in re.split(r"(?<=[.!?؟؛])\s+", block.strip()):
            if seg.strip():
                out.append(seg.strip() + " ")
    return out


#: Words that name an SSB dataset family and the evidence a table must carry to
#: represent it (document key or file name). Used to reject an SQL answer from an
#: unrelated table that merely happened to be permitted and ranked.
_FAMILY_EVIDENCE: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\bnews\b|أخبار", re.IGNORECASE), ("news",)),
    (re.compile(r"\bais fixes?\b|\bfixes?\b|نقاط AIS", re.IGNORECASE), ("fixes",)),
    (re.compile(r"\bvessel events?\b|أحداث السفن", re.IGNORECASE), ("events", "vessel-events")),
    (re.compile(r"\bship sightings?\b|مشاهدات سفن", re.IGNORECASE), ("sightings", "ship-sightings")),
    (re.compile(r"\bcontacts?\b", re.IGNORECASE), ("contacts",)),
    (re.compile(r"\bscreening\b|فحص السفن", re.IGNORECASE), ("screening",)),
    (re.compile(r"\btracked[- ]vessels?\b|السفن المتتبعة", re.IGNORECASE), ("tracked-vessels",)),
    (re.compile(r"\bmap events?\b|أحداث الخريطة", re.IGNORECASE), ("map-events",)),
)


def _sql_family_ok(question: str, document_key: str, file_name: str) -> bool:
    """False when the question names a dataset this table cannot represent.

    Only dataset-family words are checked; a question that names none keeps the
    existing ranking rules.
    """
    hay = f"{document_key} {file_name}".lower()
    families = [ev for pat, ev in _FAMILY_EVIDENCE if pat.search(question)]
    if not families:
        return True
    return all(any(x.lower() in hay for x in ev) for ev in families)


def apply_verification(ans: Answer, question: str, mode: str) -> Answer:
    """Deterministic claim verification with an explicit rollout mode.

    ``off`` does nothing. ``observe`` records the result only - no text, state,
    source, cache or SSE change. ``enforce`` removes sentences with unsupported
    claims when the verifier has a reliable basis, or abstains if nothing is
    left. The verifier never turns an unsupported answer into a supported one.
    """
    if mode == "off" or ans.not_found or not ans.text:
        return ans
    from app.evidence.model import EvidenceLedger, FactType, Provenance
    from app.evidence.verify import (
        supported_only,
        verification_summary,
        verify_answer,
    )

    ledger = EvidenceLedger()
    for src in ans.sources or []:
        ledger.add(
            FactType.OBSERVED,
            src.file_name or "source",
            "passage",
            src.text or "",
            provenance=Provenance(
                dataset=src.kind,
                document_id=src.document_id,
                source_record_id=",".join(src.chunk_ids or []),
                file_name=src.file_name,
                page=src.page,
                table=src.sheet or "",
            ),
        )
    if ans.sql:
        ledger.add(
            FactType.CALCULATED,
            "sql result",
            "query",
            ans.sql,
            provenance=Provenance(dataset="structured", extraction_method="sql"),
        )
    result = verify_answer(ans.text, ledger, question=question, source_count=len(ans.sources or []))
    ans.verification = verification_summary(result)
    if mode != "enforce" or result.ok:
        return ans
    kept = supported_only(ans.text, result)
    note = result.report(ans.language)
    if kept:
        ans.text = kept + ("\n\n" + note if note else "")
    else:
        ans.text = NOT_FOUND[ans.language]
        ans.not_found = True
        ans.answer_state = NOT_RETRIEVED
    return ans


def _attach_coverage(a: Answer, res: Any, lang: str) -> Answer:
    """Copy the authorization-safe coverage statements from a search result."""
    cov = getattr(res, "coverage", None)
    if cov is not None:
        a.coverage = cov.statements(lang)
    return a


def _format_sources(
    sources: list[SourceRef],
    budget_tokens: int,
    count: Callable[[str], int],
    query: str = "",
) -> tuple[str, list[SourceRef]]:
    """Fit sources into ``budget_tokens`` without cutting mid-sentence.

    * duplicate passages are dropped first (the same parent cited twice);
    * every source gets a fair share in rank order, leftovers are redistributed
      in a second pass, so one huge parent cannot starve the rest;
    * within a source, when not everything fits, the segments that share terms
      with the question are kept (in document order) instead of only the head -
      the answering sentence is often deep inside a long parent;
    * a source that does not fit at all is skipped, never truncated to a stub;
    * the returned sources are renumbered 1..n, so citation numbers the model
      sees always match the sources the post-checks validate against.
    """
    seen: set[str] = set()
    unique: list[SourceRef] = []
    for s in sources:
        key = " ".join((s.text or "").split())
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(s)
    if not unique or budget_tokens <= 0:
        return "", []

    q_stems = {stem(w) for w in _TOKEN.findall(query or "") if len(w) >= 3}
    segs = [_source_segments(s.text) for s in unique]
    headers = [f"[{i}] {s.label()}\n" for i, s in enumerate(unique, 1)]
    header_cost = [count(h) for h in headers]
    share = max(300, budget_tokens // len(unique))
    pos = [0] * len(unique)
    chosen: list[set[int]] = [set() for _ in unique]
    remaining = budget_tokens

    def take(i: int, cap: int) -> int:
        """Choose whole segments of source i within ``cap``; returns tokens spent.

        Segments sharing terms with the question are preferred; ties and the rest
        keep document order. A table's first line (its header) is always kept.
        """
        cand = list(range(pos[i], len(segs[i])))
        if not cand:
            return 0

        def score(k: int) -> tuple[int, int]:
            toks = {stem(w) for w in _TOKEN.findall(segs[i][k].lower()) if len(w) >= 3}
            rel = len(toks & q_stems)
            if k == 0 and "|" in segs[i][k]:
                rel += 3  # table header
            return rel, -k

        spent = 0
        for k in sorted(cand, key=score, reverse=True):
            c = count(segs[i][k])
            if spent + c > cap:
                continue
            chosen[i].add(k)
            spent += c
        if chosen[i]:
            pos[i] = max(chosen[i]) + 1
        return spent

    # pass 1: fair share (header included), in rank order
    for i in range(len(unique)):
        if remaining <= header_cost[i]:
            continue
        cap = min(share, remaining - header_cost[i])
        spent = take(i, cap)
        if chosen[i]:
            remaining -= header_cost[i] + spent
    # pass 2: leftovers, again in rank order
    for i in range(len(unique)):
        if remaining <= 0:
            break
        spent = take(i, remaining)
        remaining -= spent

    kept = [(s, [segs[i][k] for k in sorted(chosen[i])]) for i, s in enumerate(unique) if chosen[i]]
    if not kept:
        return "", []
    included = [replace(s, n=k) for k, (s, _) in enumerate(kept, 1)]
    parts = [
        f"[{src.n}] {src.label()}\n<passage>\n{''.join(seg)}\n</passage>"
        for src, (_, seg) in zip(included, kept, strict=True)
    ]
    return "\n\n".join(parts), included


def _answer_language(text: str) -> str | None:
    """Language of the answer prose (citation markers and digits ignored)."""
    return detect_language(_CITE.sub(" ", text))


# Citation recovery: an answer whose citation numbers do not match any passage keeps its
# text only if its key terms appear in the passages; the real numbers are attached then.
SUPPORT_MIN_TOKENS = 3
SUPPORT_MIN_RATIO = 0.5
_TOKEN = re.compile(r"[A-Za-z0-9]+|[\u0600-\u06FF]+")


def _content_tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text) if len(t) >= 3}


def _fallback_only(text: str) -> bool:
    """True when a reply contains the not-found sentence and (almost) nothing else."""
    rest = (text or "").strip()
    has_fallback = False
    for x in (NOT_FOUND["ar"], NOT_FOUND["en"]):
        if x in rest:
            has_fallback = True
            rest = rest.replace(x, " ")
    if not has_fallback:
        return False
    return len(_CITE.sub(" ", rest).strip()) < NOT_FOUND_MIN_CONTENT


def _supporting_sources(text: str, sources: list[SourceRef]) -> list[int]:
    """Passage numbers whose text contains enough of the answer's key terms."""
    toks = _content_tokens(_CITE.sub(" ", text))
    if len(toks) < SUPPORT_MIN_TOKENS:
        return []
    out = []
    for src in sources:
        src_toks = _content_tokens(src.text)
        if src_toks and len(toks & src_toks) / len(toks) >= SUPPORT_MIN_RATIO:
            out.append(src.n)
    return out


def _finish(
    question: str,
    standalone: str,
    lang: str,
    task: str,
    text: str,
    sources: list[SourceRef],
    fix: str | None,
) -> Answer:
    # Machine warnings are not answer content: a warning-only completion must be
    # treated exactly like an empty one, never as a supported answer.
    text = strip_notes(text).strip()
    if not text:
        # Nothing survived the post-check (e.g. an answer that was only a loop).
        return Answer(
            question, standalone, lang, task, NOT_FOUND[lang], True, sources, [], language_fix=fix
        )
    nf_sentences = (NOT_FOUND["ar"], NOT_FOUND["en"])
    if any(x in text for x in nf_sentences):
        rest = text
        for x in nf_sentences:
            rest = rest.replace(x, " ")
        rest = rest.strip()
        # A real answer that merely appends the fallback sentence must be kept: dropping
        # it loses correct, cited content (seen on the Security Council resolutions q).
        if len(_CITE.sub(" ", rest).strip()) >= NOT_FOUND_MIN_CONTENT:
            text = rest
        else:
            return Answer(
                question,
                standalone,
                lang,
                task,
                NOT_FOUND[lang],
                True,
                sources,
                [],
                language_fix=fix,
            )
    valid = {s.n for s in sources}
    cited: list[int] = []
    invalid = 0

    def keep(m: re.Match[str]) -> str:
        nonlocal invalid
        n = int(m.group(1))
        if n in valid:
            if n not in cited:
                cited.append(n)
            return m.group(0)
        invalid += 1
        return ""

    text = _CITE.sub(keep, text)
    if invalid and not cited and sources:
        # The answer cited numbers that are not passage numbers (e.g. a bibliography's own
        # item numbers). Keep the text only when its key terms are in the passages, and
        # attach the real passage numbers; otherwise the answer is unsupported: refuse.
        support = _supporting_sources(text, sources)
        if not support:
            return Answer(
                question,
                standalone,
                lang,
                task,
                NOT_FOUND[lang],
                True,
                sources,
                [],
                language_fix=fix,
            )
        text = text.rstrip() + " " + "".join(f"[{n}]" for n in support)
    # A sentence that cites a passage which does not support it, while another passage
    # does, is a citation error, not a content error: move the marker to the supporter.
    reattached = 0
    parts = re.split(r"([.!?؟؛]\s+|\n+)", text)
    for i in range(0, len(parts), 2):
        sent = parts[i]
        nums = {int(m) for m in _CITE.findall(sent)}
        if not nums:
            continue
        support = set(_supporting_sources(sent, sources))
        if nums & support or not support:
            continue
        parts[i] = (
            _CITE.sub("", sent).rstrip() + " " + "".join(f"[{n}]" for n in sorted(support)[:2])
        )
        reattached += 1
    text = "".join(parts)
    cited = sorted({int(m) for m in _CITE.findall(text)})
    return Answer(
        question,
        standalone,
        lang,
        task,
        text,
        False,
        sources,
        cited,
        invalid_citations=invalid,
        language_fix=fix,
        citations_reattached=reattached,
    )
