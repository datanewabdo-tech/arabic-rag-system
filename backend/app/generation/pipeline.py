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
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.language import detect_language
from app.core.settings import Settings
from app.core.textutils import is_repeat, line_tokens
from app.db.models import Chunk, Document, DocumentRole, DocumentVersion, Unit
from app.generation.prompts import PromptTemplate, load_prompt
from app.generation.safety import (
    has_foreign_script,
    strip_foreign_tokens,
    unsupported_numbers,
)
from app.generation.table_sql import (
    SQLRejected,
    format_result,
    permitted_tables,
    run_sql,
)
from app.generation.tablecalc import compute as compute_table
from app.generation.tablecalc import merge_rows, render as render_table
from app.ingestion.enrich import EnrichmentClient
from app.retrieval.search import Retriever, Section
from app.services.storage import Storage

NOT_FOUND = {
    "ar": "لم يتم العثور على هذه المعلومة في المستندات المتاحة.",
    "en": "This information was not found in the available documents.",
}
# A reply that contains the fallback sentence plus at least this much other prose is a
# real answer (Qwen3 sometimes appends the sentence); only a fallback-only reply is refused.
NOT_FOUND_MIN_CONTENT = 40
LANG_NAME = {"ar": "Arabic", "en": "English"}
# Prompt versions in use (others: v1). Changing a version changes the LLM cache key.
PROMPT_VERSIONS = {"sql": "v2", "router": "v2", "answer_ar": "v3", "answer_en": "v3"}
ROUTES = {"fact", "summary", "compare", "table_calc", "metadata", "chitchat"}
#: A source chunk is suspect below this extraction quality score, or when its unit's
#: quality reasons mention corruption - the answer then carries a one-line warning.
UNRELIABLE_QUALITY = 0.5
_SUSPECT_QUALITY_FLAGS = (
    "reversed Arabic words",
    "suspected_corrupted_arabic_text_layer",
    "corrupted text layer",
    "split/isolated Arabic letters",
)
_CITE = re.compile(r"\[(\d{1,2})\]")
_CHITCHAT = re.compile(
    r"^\W*(السلام عليكم|مرحبا|أهلا|اهلا|شكرا|شكراً|صباح الخير|مساء الخير|hi|hello|hey|thanks|"
    r"thank you|good (morning|evening)|bye|مع السلامة)\W*$",
    re.IGNORECASE,
)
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
SOURCE_CHAR_BUDGET = 14000  # upper bound; lowered to fit LLM_MAX_CONTEXT_TOKENS
# Tokens reserved for the prompt template, question and answer; the rest of the context
# window holds sources. Characters per token is conservative for Arabic (~2.5-3).
PROMPT_RESERVE_TOKENS = 1400
CHARS_PER_TOKEN = 2.5


def source_char_budget(max_context_tokens: int) -> int:
    """Characters of source text that fit the model's context window."""
    usable = max(max_context_tokens - PROMPT_RESERVE_TOKENS, 512)
    return min(SOURCE_CHAR_BUDGET, int(usable * CHARS_PER_TOKEN))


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
    language_fix: str | None = None  # None | regenerated | translated | failed
    sql: str | None = None
    llm_error: str | None = None
    timings_ms: dict[str, float] = field(default_factory=dict)
    retrieval_candidates: list[dict[str, Any]] = field(default_factory=list)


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
            )
        }

    # ------------------------------------------------------------------ helpers
    # Answer A/B (Qwen3-8B-AWQ, Dec 2026): no-think answers were equal or better, never
    # emptied by hidden reasoning, and far fewer runs hit the token limit. Answer calls
    # therefore use no-think too; the LLM client still retries on length/empty output.
    _NO_THINK = {"router", "condense", "chitchat", "translate_answer", "answer_ar", "answer_en"}

    def _call(self, name: str, values: dict[str, str], *, no_think: bool | None = None) -> tuple[str | None, str | None]:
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
        return ans

    def _route(self, q: str) -> str:
        words = q.split()
        doc_q = bool(_DOC_QUESTION.search(q))
        if _CHITCHAT.search(q.strip()) and len(words) <= 8 and not doc_q:
            return "chitchat"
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
        if route == "chitchat" and doc_q:
            route = "fact"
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
        res = self.retriever.search(standalone, roles, top_k=top_k)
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
            return a
        sections = res.sections
        if task == "compare":
            # at most 2 sections per document so one document cannot crowd out the others;
            # up to 5 documents (a cap of 3 dropped the 2nd compared document in q130)
            sections = _diverse(sections, per_doc=2, docs=5)
        sources = _sources_from_sections(sections)
        a = self._generate(question, standalone, lang, task, sources, t)
        a.retrieval_candidates = cands
        return a

    def _compare(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        return self._fact(question, standalone, lang, roles, t, top_k=10, task="compare")

    def _summary(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        t0 = time.perf_counter()
        res = self.retriever.search(standalone, roles, top_k=12)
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
        return self._generate(question, standalone, lang, "summary", sources, t)

    def _table_calc(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        t0 = time.perf_counter()
        res = self.retriever.search(standalone, roles, top_k=8)
        versions = list(dict.fromkeys(h.version_id for h in res.hits))[:3]
        with self.session_factory() as s:
            tables = permitted_tables(s, roles, versions or None)
            if not tables:
                tables = permitted_tables(s, roles)[:8]
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        if not tables:
            a = self._table_from_chunks(question, standalone, lang, res, t)
            return a if a is not None else self._fact(question, standalone, lang, roles, t)
        schemas = "\n\n".join(tb.schema for tb in tables[:8])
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
            used = [tb for tb in tables if tb.name in result["sql"]] or tables[:1]
            tb = used[0]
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
        a = self._table_from_chunks(question, standalone, lang, res, t)
        if a is not None:
            return a
        self.stats["sql_fallback_to_fact"] += 1
        a = self._fact(question, standalone, lang, roles, t)
        a.route = "table_calc->fact"
        return a

    def _table_from_chunks(
        self, question: str, standalone: str, lang: str, res, t: dict[str, float]
    ) -> Answer | None:
        """Exact arithmetic over the stored table rows when text-to-SQL has no data.

        The DuckDB table store can be missing (for example after a container
        recreate when ``/data`` is not a volume), but every extracted row is also
        kept as text chunks. When the question is a count/min/max/sum/compare/
        above-X question about such a table, evaluate it over *all* chunks of the
        matched version (the complete table) and answer deterministically.
        """
        hit = next((h for h in res.hits if h.text), None)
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
        t0 = time.perf_counter()
        res = self.retriever.search(standalone, roles, top_k=10)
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
        return Answer(question, standalone, lang, route, NOT_FOUND[lang], True, [], [])

    def _generate(
        self,
        question: str,
        standalone: str,
        lang: str,
        task: str,
        sources: list[SourceRef],
        t: dict[str, float],
    ) -> Answer:
        prompt = "answer_ar" if lang == "ar" else "answer_en"
        task_text = TASKS.get(task, "")
        task_line = task_text[lang] if isinstance(task_text, dict) else task_text
        values: dict[str, str] = {
            "sources": _format_sources(
                sources, source_char_budget(self.settings.llm.max_context_tokens)
            ),
            "question": standalone,
            "task": task_line,
        }
        t0 = time.perf_counter()
        text, err = self._call(prompt, values)
        if (
            text is not None
            and sources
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
            return Answer(question, standalone, lang, task, "", False, sources, [], llm_error=err)
        text = _dedupe_and_cap(text)
        text, fix = self._language_check(text, lang, prompt, values, t)
        text = self._script_check(text, lang, prompt, values, t)
        text = self._number_check(text, standalone, lang, sources, t)
        a = _finish(question, standalone, lang, task, text, sources, fix)
        if not a.not_found:
            # after the not-found decision: the warning must never turn an empty or
            # refused answer into a "real" one
            a.text = self._quality_warning(a.text, lang, sources)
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
        self, text: str, question: str, lang: str, sources: list[SourceRef], t: dict[str, float]
    ) -> str:
        """Caution line when the answer states numbers the passages do not support."""
        t0 = time.perf_counter()
        bad = unsupported_numbers(text, [s.text or "" for s in sources], question)
        t["number_check"] = (time.perf_counter() - t0) * 1000
        if not bad:
            return text
        self.stats["answer_numbers_unverified"] += 1
        caution = {
            "ar": "تنبيه: بعض الأرقام في الإجابة أعلاه لم ترد في المصادر المسترجعة، فتحقق منها قبل الاعتماد عليها.",
            "en": "Note: some numbers in the answer above do not appear in the retrieved sources; verify them before relying on them.",
        }[lang]
        return text.rstrip() + "\n\n" + caution

    def _quality_warning(self, text: str, lang: str, sources: list[SourceRef]) -> str:
        """One-line warning when a cited passage comes from a corrupt or low-quality page.

        Reads the stored chunk/unit quality - never re-extracts anything. The UN Arabic
        file's first page scores 0.852 but carries the reason "reversed Arabic words",
        so the reason (not only the score) decides.
        """
        by_chunk = {cid: s for s in sources for cid in s.chunk_ids}
        if not by_chunk or not text.strip():
            return text
        with self.session_factory() as s:
            rows = s.execute(
                select(Chunk.id, Chunk.quality_score, Unit.quality_flags)
                .outerjoin(Unit, Unit.id == Chunk.unit_id)
                .where(Chunk.id.in_([_uuid(c) for c in by_chunk]))
            ).all()
        bad: list[str] = []
        for cid, qs, flags in rows:
            reasons = json.dumps(flags or {}, ensure_ascii=False)
            if (qs is not None and qs < UNRELIABLE_QUALITY) or any(
                r in reasons for r in _SUSPECT_QUALITY_FLAGS
            ):
                src = by_chunk.get(str(cid))
                if src is None:
                    continue
                loc = f" {src.page}" if src.page else (f" {src.sheet}" if src.sheet else "")
                lbl = f"{src.file_name}{loc}"
                if lbl not in bad:
                    bad.append(lbl)
        if not bad:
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


def _format_sources(sources: list[SourceRef], budget: int = SOURCE_CHAR_BUDGET) -> str:
    parts = []
    for s in sources:
        body = s.text[: budget // max(len(sources), 1)]
        parts.append(f"[{s.n}] {s.label()}\n{body}")
    return "\n\n".join(parts)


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
    text = text.strip()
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
                question, standalone, lang, task, NOT_FOUND[lang], True, sources, [], language_fix=fix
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
                question, standalone, lang, task, NOT_FOUND[lang], True, sources, [], language_fix=fix
            )
        text = text.rstrip() + " " + "".join(f"[{n}]" for n in support)
        cited = support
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
    )
