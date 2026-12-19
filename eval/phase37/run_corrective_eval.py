"""Measure the staged corrective-retrieval gate on independent dev/validation sets.

Shadow and on modes run the same deterministic pipeline. The only difference is
whether an unrestricted retry replaces the first retrieval. No model, query,
permission set, relevance threshold or corpus hint is otherwise changed.
"""

from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path
from typing import Any

from pipeline_common import HERE, build_pipeline, expected_checks, load_jsonl

OUT = HERE / "results" / "corrective_eval.json"


def _run(pipe: Any, settings: Any, item: dict[str, Any], mode: str, roles: list[int]) -> dict[str, Any]:
    settings.corrective_retrieval_mode = mode
    before = dict(pipe.stats)
    t0 = time.perf_counter()
    ans = pipe.answer(item["question"], roles)
    wall = (time.perf_counter() - t0) * 1000
    checks = expected_checks(item, ans)
    delta = {k: pipe.stats[k] - before.get(k, 0) for k in ("corrective_attempted", "corrective_helped", "corrective_no_change")}
    return {
        "mode": mode,
        "answer": ans,
        "checks": checks,
        "expected_ok": all(checks.values()),
        "wall_ms": wall,
        "timings_ms": dict(ans.timings_ms),
        "delta": {k: int(v) for k, v in delta.items() if v},
        "corrective": ans.corrective,
        "not_found": bool(ans.not_found),
        "text": ans.text or "",
        "sources": [s.file_name for s in ans.sources or []],
    }


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(p * (len(ordered) - 1)))], 2)


def _summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    shadow, on = [], []
    for r in rows:
        shadow.append(r["shadow"])
        on.append(r["on"])
    triggered = [r for r in rows if r["shadow"]["delta"].get("corrective_attempted")]
    helped = [r for r in triggered if r["on"]["expected_ok"] and not r["shadow"]["expected_ok"]]
    harmed = [r for r in triggered if r["shadow"]["expected_ok"] and not r["on"]["expected_ok"]]
    unchanged = [r for r in triggered if r not in helped and r not in harmed]
    false_trigger = [r for r in triggered if not r["shadow"]["delta"].get("corrective_helped")]
    deltas = [r["on"]["wall_ms"] - r["shadow"]["wall_ms"] for r in triggered]
    return {
        "n": len(rows),
        "shadow_expected_pass": sum(1 for x in shadow if x["expected_ok"]),
        "on_expected_pass": sum(1 for x in on if x["expected_ok"]),
        "trigger_rate": round(len(triggered) / max(1, len(rows)), 3),
        "triggered": len(triggered),
        "false_triggers": len(false_trigger),
        "false_trigger_rate": round(len(false_trigger) / max(1, len(triggered)), 3),
        "helped": len(helped),
        "harmed": len(harmed),
        "no_change": len(unchanged),
        "helped_ids": [r["id"] for r in helped],
        "harmed_ids": [r["id"] for r in harmed],
        "false_trigger_ids": [r["id"] for r in false_trigger][:20],
        "additional_latency_p50_ms": _pct(deltas, 0.5),
        "additional_latency_p95_ms": _pct(deltas, 0.95),
        "shadow_wall_p50_ms": _pct([x["wall_ms"] for x in shadow], 0.5),
        "shadow_wall_p95_ms": _pct([x["wall_ms"] for x in shadow], 0.95),
        "on_wall_p50_ms": _pct([x["wall_ms"] for x in on], 0.5),
        "on_wall_p95_ms": _pct([x["wall_ms"] for x in on], 0.95),
    }


def main() -> int:
    from app.core.settings import Settings

    settings = Settings()
    settings.verifier_mode = "observe"
    pipe, _, roles = build_pipeline(settings)
    items = load_jsonl(HERE / "development_questions.jsonl") + load_jsonl(
        HERE / "validation_questions.jsonl"
    )
    rows: list[dict[str, Any]] = []
    for item in items:
        shadow = _run(pipe, settings, item, "shadow", roles)
        on = _run(pipe, settings, item, "on", roles)
        row = {
            "id": item["id"],
            "split": "development" if item["id"] in {x["id"] for x in items[:60]} else "validation",
            "category": item.get("category", ""),
            "lang": item.get("lang", ""),
            "question": item["question"],
            "shadow": shadow,
            "on": on,
            "authorization_scope_identical": [s.lower() for s in shadow["sources"]]
            == [s.lower() for s in on["sources"]],
        }
        rows.append(row)
        if shadow["delta"].get("corrective_attempted"):
            print(
                f"trigger {row['id']} helped_delta={shadow['delta']} "
                f"shadow_ok={shadow['expected_ok']} on_ok={on['expected_ok']}",
                flush=True,
            )

    # Deliberate explicit-restriction probes. The inferred hint may be removed
    # only when the user did not state a restriction.
    probes = [
        "Which vessels are listed in the SSB documents only?",
        "أي سفن مذكورة في مستندات SSB فقط؟",
        "Summarise the budget using the main documents only.",
    ]
    probe_rows: list[dict[str, Any]] = []
    original_search = pipe.retriever.search
    for i, question in enumerate(probes, 1):
        item = {"id": f"restriction-{i}", "question": question, "expected": "", "category": "restriction", "lang": "en"}
        calls: list[str | None] = []

        def counted_search(query, call_roles, top_k=None, corpus=None):
            calls.append(corpus)
            return original_search(query, call_roles, top_k=top_k, corpus=corpus)

        pipe.retriever.search = counted_search
        try:
            shadow = _run(pipe, settings, item, "shadow", roles)
            on = _run(pipe, settings, item, "on", roles)
        finally:
            pipe.retriever.search = original_search
        probe_rows.append(
            {
                "question": question,
                "shadow_corrective": shadow["corrective"],
                "on_corrective": on["corrective"],
                "hint_removed": bool((on["corrective"] or {}).get("hint_removed")),
                "retrieval_corpora": calls,
                "retry_blocked": all(c is not None for c in calls),
                "answer": on["text"][:300],
            }
        )

    payload = {
        "candidate": os.environ.get("RAG_CANDIDATE", "source"),
        "method": "same query, permissions, thresholds and model; one retry without inferred corpus hint",
        "combined": _summarise(rows),
        "by_split": {
            split: _summarise([r for r in rows if r["split"] == split])
            for split in ("development", "validation")
        },
        "explicit_restriction_probes": probe_rows,
        "authorization_scope_violations": sum(
            1 for r in rows if not r["authorization_scope_identical"]
        ),
        "rows": [
            {
                k: v
                for k, v in r.items()
                if k not in ("shadow", "on")
            }
            | {
                "shadow": {k: v for k, v in r["shadow"].items() if k not in ("answer",)},
                "on": {k: v for k, v in r["on"].items() if k not in ("answer",)},
            }
            for r in rows
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("SUMMARY " + json.dumps(payload["combined"], ensure_ascii=False))
    print("RESTRICTIONS " + json.dumps(probe_rows, ensure_ascii=False)[:1200])
    print(f"written {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
