"""Deliberate, deterministic corrective-retrieval probes.

The independent question sets produced no natural corrective triggers, so this
probe controls only the retrieval outcome: a filtered search returns no hits and
an unfiltered search returns a fixed passage. The query, permissions, model,
prompts and thresholds are unchanged. It measures trigger/false-trigger,
help/harm/no-change, role preservation and explicit-restriction preservation.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

from pipeline_common import HERE, build_pipeline

OUT = HERE / "results" / "corrective_probe.json"

HIT_TEXT = "Project code: ALPHA-42. The SSB note records this code."


def _result(query: str, roles: list[int], text: str | None) -> Any:
    from app.retrieval.search import Hit, SearchResult, Section

    if text is None:
        return SearchResult(query, "en", None, [], [], [], True, {"probe": 0.0})
    parent_id = str(uuid.uuid4())
    hit = Hit(
        chunk_id=str(uuid.uuid4()),
        document_id=str(uuid.uuid4()),
        version_id=str(uuid.uuid4()),
        file_name="ssb-probe.md",
        page=1,
        slide=None,
        sheet=None,
        heading_path="Probe",
        text=text,
        context_header="SSB probe",
        parent_id=parent_id,
        allowed_role_ids=list(roles),
        fusion_score=1.0,
        rerank_score=1.0,
        language="en",
    )
    return SearchResult(
        query, "en", None, [hit], [hit], [Section(parent_id, text, [hit])], False, {"probe": 0.0}
    )


def _run_case(
    pipe: Any,
    settings: Any,
    roles: list[int],
    question: str,
    *,
    filtered_text: str | None,
    unfiltered_text: str | None,
    mode: str,
) -> dict[str, Any]:
    settings.corrective_retrieval_mode = mode
    calls: list[dict[str, Any]] = []

    def fake_search(
        query: str, call_roles: list[int], top_k: int | None = None, corpus: str | None = None
    ) -> Any:
        calls.append({"roles": list(call_roles), "corpus": corpus, "top_k": top_k})
        return _result(
            query, list(call_roles), filtered_text if corpus is not None else unfiltered_text
        )

    original = pipe.retriever.search
    pipe.retriever.search = fake_search
    before = dict(pipe.stats)
    t0 = time.perf_counter()
    try:
        ans = pipe.answer(question, roles)
    finally:
        pipe.retriever.search = original
    wall = (time.perf_counter() - t0) * 1000
    delta = {
        k: pipe.stats[k] - before.get(k, 0)
        for k in ("corrective_attempted", "corrective_helped", "corrective_no_change")
    }
    return {
        "mode": mode,
        "question": question,
        "text": ans.text or "",
        "not_found": bool(ans.not_found),
        "expected_code_present": "ALPHA-42" in (ans.text or ""),
        "unexpected_code_present": "BETA-99" in (ans.text or ""),
        "calls": calls,
        "delta": {k: int(v) for k, v in delta.items() if v},
        "corrective": ans.corrective,
        "wall_ms": round(wall, 2),
        "roles_identical": all(c["roles"] == roles for c in calls),
    }


def main() -> int:
    from app.core.settings import Settings

    settings = Settings()
    settings.verifier_mode = "observe"
    pipe, _, roles = build_pipeline(settings)
    questions = [
        "According to the SSB note, what is the project code?",
        "What does the SSB note state about the project code?",
        "وفقًا لمذكرة SSB، ما رمز المشروع؟",
        "ما رمز المشروع المذكور في مذكرة SSB؟",
        "In the SSB documents, which project code is recorded?",
        "What is the project code in the SSB dataset?",
        "According to the maritime note, what is the project code?",
        "ما رمز المشروع في بيانات SSB؟",
        "Which project code do the SSB records show?",
        "Show the project code from the SSB note.",
        "What is رمز المشروع in the SSB note?",
        "According to the SSB documents, what code identifies the project?",
    ]
    cases: dict[str, dict[str, Any]] = {}
    # 36 controlled cases: each controls only retrieval outcomes.
    for i in range(36):
        scenario = i % 4
        question = questions[i % len(questions)]
        mode = "on" if i % 2 else "shadow"
        if scenario == 0:  # widening helps
            filtered, unfiltered = None, HIT_TEXT
        elif scenario == 1:  # widening harms (unrelated passage)
            filtered, unfiltered = None, "Project code: BETA-99."
        elif scenario == 2:  # retry unnecessary: the filtered search already answered
            filtered, unfiltered = HIT_TEXT, HIT_TEXT
        else:  # false trigger: retry finds nothing
            filtered, unfiltered = None, None
        cases[f"c{i + 1:02d}_{['help', 'harm', 'no_retry', 'false'][scenario]}_{mode}"] = _run_case(
            pipe,
            settings,
            roles,
            question,
            filtered_text=filtered,
            unfiltered_text=unfiltered,
            mode=mode,
        )
    restricted = [
        "According to the SSB documents only, what is the project code?",
        "في مستندات SSB فقط، ما رمز المشروع؟",
        "Restrict the search to the SSB documents only and give the project code.",
        "استخدم بيانات SSB وحدها وأعطني رمز المشروع.",
    ]
    for i, question in enumerate(restricted):
        cases[f"r{i + 1:02d}_explicit_restriction"] = _run_case(
            pipe, settings, roles, question, filtered_text=None, unfiltered_text=HIT_TEXT, mode="on"
        )
    # Measure a real retriever call without an inferred hint against one with a
    # hint; this bounds the cost of the retry used by corrective retrieval.
    timing: dict[str, list[float]] = {"filtered": [], "unfiltered": []}
    for query in ("What is the AIS contact policy?", "What does the SSB screening guide say?"):
        for corpus, key in (("ssb", "filtered"), (None, "unfiltered")):
            for _ in range(3):
                t0 = time.perf_counter()
                pipe.retriever.search(query, roles, top_k=5, corpus=corpus)
                timing[key].append((time.perf_counter() - t0) * 1000)

    def helped(c: dict[str, Any]) -> bool:
        return bool(c["delta"].get("corrective_helped"))

    def attempted(c: dict[str, Any]) -> bool:
        return bool(c["delta"].get("corrective_attempted"))

    explicit = [c for k, c in cases.items() if k.endswith("explicit_restriction")]
    payload = {
        "candidate": os.environ.get("RAG_CANDIDATE", "source"),
        "method": "retrieval outcome is controlled; query, roles, model, prompts and thresholds are not",
        "cases": cases,
        "summary": {
            "cases": len(cases),
            "triggered": sum(1 for c in cases.values() if attempted(c)),
            "false_triggers": sum(1 for c in cases.values() if attempted(c) and not helped(c)),
            "helped": sum(1 for c in cases.values() if helped(c)),
            "harmed": sum(1 for c in cases.values() if c["unexpected_code_present"]),
            "roles_always_identical": all(c["roles_identical"] for c in cases.values()),
            "explicit_restriction_retry_blocked": sum(1 for c in explicit if len(c["calls"]) == 1),
            "explicit_restriction_answer_withheld": sum(
                1 for c in explicit if not c["expected_code_present"]
            ),
            "explicit_cases": len(explicit),
            "mean_real_retriever_filtered_ms": round(
                sum(timing["filtered"]) / len(timing["filtered"]), 2
            ),
            "mean_real_retriever_unfiltered_ms": round(
                sum(timing["unfiltered"]) / len(timing["unfiltered"]), 2
            ),
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    for name, c in cases.items():
        print(name, c["delta"], c["calls"], c["text"][:120].replace("\n", " | "))
    print(f"written {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
