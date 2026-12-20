"""WS6: routing latency with and without the deterministic fast path.

    python eval/phase37/run_routing_bench.py

Same questions, same model, same process: the fast path is disabled only by
replacing the module-level predicate for the second half of the run.
"""

from __future__ import annotations

import json
import statistics
import time

from pipeline_common import HERE, build_pipeline, load_jsonl


def pct(values: list[float], p: float) -> float:
    values = sorted(values)
    return round(values[min(len(values) - 1, int(p * (len(values) - 1)))], 2) if values else 0.0


def main() -> int:
    from app.core.settings import Settings
    from app.generation import pipeline as pm

    settings = Settings()
    pipe, _, _ = build_pipeline(settings)
    questions = [
        "Please answer: " + it["question"]
        for it in (
            load_jsonl(HERE / "development_questions.jsonl")
            + load_jsonl(HERE / "validation_questions.jsonl")
        )[:15]
    ]
    out = {}
    for label, fast in (("fast_path", True), ("llm_router", False)):
        original = pm.structured_fast_path
        pm.structured_fast_path = (
            (lambda q, fn=original: bool(fn(q))) if fast else (lambda q: False)
        )
        before = dict(pipe.stats)
        times: list[float] = []
        routes: list[str] = []
        try:
            for q in questions:
                t0 = time.perf_counter()
                routes.append(pipe._route(q))
                times.append((time.perf_counter() - t0) * 1000)
        finally:
            pm.structured_fast_path = original
        calls = pipe.stats.get("llm_calls", 0) - before.get("llm_calls", 0)
        out[label] = {
            "n": len(times),
            "llm_calls": int(calls),
            "p50_ms": pct(times, 0.5),
            "p95_ms": pct(times, 0.95),
            "mean_ms": round(statistics.mean(times), 2),
            "routes": {r: routes.count(r) for r in sorted(set(routes))},
        }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    path = HERE / "results" / "routing_bench.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"written {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
