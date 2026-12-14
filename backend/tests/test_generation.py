"""Query pipeline rules enforced in code (no real LLM, no database)."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from typing import Any

import pytest

from app.generation import pipeline as gp
from app.generation.table_sql import SQLRejected, validate
from app.ingestion.enrich import EnrichResult


def _src(n: int) -> gp.SourceRef:
    return gp.SourceRef(n, "section", f"f{n}.pdf", f"v{n}", f"d{n}", page=n, text="x")


def test_finish_keeps_valid_citations_and_removes_invalid() -> None:
    a = gp._finish(
        "q",
        "q",
        "ar",
        "fact",
        "مدة الإجازة 30 يوماً [1]. وتُرحّل 15 يوماً [2][7].",
        [_src(1), _src(2)],
        None,
    )
    assert a.cited == [1, 2] and a.invalid_citations == 1 and "[7]" not in a.text
    assert not a.not_found


@pytest.mark.parametrize(
    "lang,text",
    [
        ("ar", "لم يتم العثور على هذه المعلومة في المستندات المتاحة."),
        ("en", "Sorry. This information was not found in the available documents."),
        (
            "en",
            "لم يتم العثور على هذه المعلومة في المستندات المتاحة.",
        ),  # wrong language: normalised
    ],
)
def test_not_found_detected_and_normalised(lang: str, text: str) -> None:
    a = gp._finish("q", "q", lang, "fact", text, [_src(1)], None)
    assert a.not_found and a.text == gp.NOT_FOUND[lang] and a.cited == []


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE t1",
        "SELECT * FROM t1; DELETE FROM t1",
        "COPY t1 TO 'x.csv'",
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM secret_table",
        "ATTACH 'x.db' AS y",
        "PRAGMA database_list",
    ],
)
def test_sql_validation_rejects(sql: str) -> None:
    with pytest.raises(SQLRejected):
        validate(sql, {"t1"})


def test_sql_validation_accepts_select_and_with() -> None:
    assert validate('SELECT count(*) FROM "t1" WHERE "dept" = \'IT\';', {"t1"})
    assert validate("WITH x AS (SELECT * FROM t1) SELECT count(*) FROM x", {"t1", "x"})


class _FakeLLM:
    model_label = "fake:model"

    def __init__(self, replies: dict[str, list[str | None]]) -> None:
        self.replies = replies
        self.calls: list[str] = []

    def complete(
        self,
        session: Any,
        prompt: Any,
        values: dict[str, str],
        stats: Counter[str],
        no_think: bool = False,
    ) -> EnrichResult:
        self.calls.append(prompt.name)
        text = self.replies.get(prompt.name, ["{}"]).pop(0)
        return EnrichResult(text, "ok" if text else "failed", None if text else "down")


@contextmanager
def _session() -> Any:
    class S:
        def commit(self) -> None:
            pass

    yield S()


def _pipe(replies: dict[str, list[str | None]]) -> tuple[gp.QueryPipeline, _FakeLLM]:
    from app.core.settings import Settings

    llm = _FakeLLM(replies)
    p = gp.QueryPipeline(Settings(), None, _session, None, llm=llm)  # type: ignore[arg-type]
    return p, llm


def test_route_rules_and_llm() -> None:
    p, llm = _pipe({"router": ['{"route": "table_calc"}', '{"route": "fact"}', "not json"]})
    assert p._route("السلام عليكم، شكراً لمساعدتك") == "chitchat"
    assert llm.calls == []  # greetings never reach the LLM
    assert p._route("كم عدد موظفي تقنية المعلومات؟") == "table_calc"
    assert p._route("Which documents mention the travel policy?") == "metadata"  # rule hint
    assert p._route("ما هي المدة؟") == "fact"  # invalid JSON -> fact


def test_language_post_check_regenerates_then_translates() -> None:
    p, llm = _pipe({"answer_en": ["Annual leave is 30 days [1]."], "translate_answer": []})
    text, fix = p._language_check(
        "الإجازة السنوية 30 يوماً [1].",
        "en",
        "answer_en",
        {"task": "", "sources": "", "question": "q"},
        {},
    )
    assert fix == "regenerated" and text.startswith("Annual")
    p, llm = _pipe(
        {
            "answer_en": ["لا تزال بالعربية [1]."],
            "translate_answer": ["Annual leave is 30 days [1]."],
        }
    )
    text, fix = p._language_check(
        "الإجازة 30 يوماً [1].", "en", "answer_en", {"task": "", "sources": "", "question": "q"}, {}
    )
    assert fix == "translated" and "[1]" in text
    assert llm.calls == ["answer_en", "translate_answer"]


def test_diverse_sections_for_compare() -> None:
    from app.retrieval.search import Hit, Section

    def sec(doc: str) -> Section:
        h = Hit("c", doc, "v", f"{doc}.pdf", 1, None, None, None, "t", "", None, [1], 0.0)
        return Section(None, "t", [h])

    out = gp._diverse(
        [sec("a"), sec("a"), sec("a"), sec("b"), sec("c"), sec("d")], per_doc=2, docs=3
    )
    assert [s.hits[0].document_id for s in out] == ["a", "a", "b", "c"]
