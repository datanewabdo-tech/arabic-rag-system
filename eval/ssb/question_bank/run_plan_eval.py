"""WS1C.4: plan accuracy against hand-written gold plans (Arabic and English).

    python eval/ssb/question_bank/run_plan_eval.py                  # deterministic fast path
    python eval/ssb/question_bank/run_plan_eval.py --llm            # + Qwen planner fallback
    python eval/ssb/question_bank/run_plan_eval.py --llm --llm-only # LLM planner for every item

Gold plans are written by hand from the question meaning, independently of the
fast-path regexes. Latency is measured here; GPU queue time is the difference
between wall time and the model-reported time when available.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
GOLD = HERE.parent / "question_bank_derived" / "planner_gold.jsonl"


def _norm(text: Any) -> str:
    t = str(text or "").casefold()
    t = re.sub(r"[\u064b-\u0652\u0670\u0640]", "", t)
    for a in "أإآ":
        t = t.replace(a, "ا")
    return " ".join(t.replace("ى", "ي").replace("ة", "ه").split())


def _match_param(key: str, gold: Any, got: Any) -> bool:
    if got is None:
        return False
    if key in ("vessel", "vessel_a", "vessel_b"):
        g = _norm(gold)
        got_n = _norm(got)
        if str(gold).strip().isdigit():
            return str(gold) in str(got)
        toks = [t for t in g.split() if len(t) >= 4 and not t.isdigit()]
        return all(t in got_n for t in toks) if toks else g in got_n
    if key == "dataset":
        return _norm(gold).split("/")[-1].split(".")[0] in _norm(got)
    if isinstance(gold, (int, float)):
        try:
            return float(got) == float(gold)
        except (TypeError, ValueError):
            return False
    return _norm(gold) == _norm(got)


def score_plan(plan: Any, gold: dict[str, Any]) -> dict[str, Any]:
    if plan is None:
        return {"ok": False, "reason": "no plan"}
    if plan.status != "supported":
        return {"ok": False, "reason": f"status {plan.status}", "op_ok": False}
    if not plan.steps:
        return {"ok": False, "reason": "empty plan"}
    step = plan.steps[0]
    op_ok = step.op == gold["op"]
    params_ok = all(
        _match_param(k, v, step.params.get(k)) for k, v in (gold.get("params") or {}).items()
    )
    return {
        "ok": bool(op_ok and params_ok),
        "op_ok": op_ok,
        "params_ok": params_ok,
        "planned_op": step.op,
        "planned_params": step.params,
    }


def _llm_plan(question: str, lang: str) -> tuple[Any, float, dict[str, Any]]:
    from app.core.settings import get_settings
    from app.generation.prompts import load_prompt
    from app.ssb.planner import validate_plan

    template = load_prompt("generation", "ssb_plan", "v1")
    messages = template.render(question=question, lang=lang)
    s = get_settings()
    body = json.dumps(
        {
            "model": s.llm.model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": template.max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    ).encode()
    req = urllib.request.Request(
        s.llm.base_url.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read())
    seconds = time.perf_counter() - t0
    usage = data.get("usage") or {}
    text = (data["choices"][0]["message"]["content"] or "").strip()
    text = re.sub(r"^.*?</think>\s*", "", text, flags=re.S)
    m = re.search(r"\{.*\}", text, re.S)
    try:
        plan = validate_plan(json.loads(m.group(0)) if m else {})
    except Exception:  # noqa: BLE001 - a bad plan is a measurement, not a crash
        plan = None
    return plan, seconds, usage


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return round(values[min(len(values) - 1, int(p * (len(values) - 1)))], 3)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--llm-only", action="store_true")
    ap.add_argument("--gold", default=str(GOLD))
    ap.add_argument("--out", default=str(HERE.parent / "question_bank_derived" / "results" / "plan_eval.json"))
    args = ap.parse_args()
    from app.ssb.planner import plan_deterministic

    items = [json.loads(x) for x in Path(args.gold).read_text(encoding="utf-8").splitlines() if x.strip()]
    rows = []
    for it in items:
        t0 = time.perf_counter()
        fast = plan_deterministic(it["question"])
        fast_s = time.perf_counter() - t0
        chosen = fast
        llm_s = None
        usage: dict[str, Any] = {}
        if args.llm and (args.llm_only or fast is None):
            chosen, llm_s, usage = _llm_plan(it["question"], it["lang"])
        result = score_plan(chosen, it["gold"])
        rows.append(
            {
                "id": it["id"],
                "lang": it["lang"],
                "gold_op": it["gold"]["op"],
                "fast_hit": fast is not None,
                "llm_used": llm_s is not None,
                "fast_seconds": round(fast_s, 4),
                "llm_seconds": round(llm_s, 3) if llm_s is not None else None,
                "usage": usage,
                **result,
            }
        )
        print(f"[{it['id']}] ok={result['ok']} fast={fast is not None} {result.get('planned_op')} {result.get('reason','')}", flush=True)
    n = len(rows)
    by_lang = {
        lang: [r for r in rows if r["lang"] == lang] for lang in ("ar", "en")
    }
    summary = {
        "n": n,
        "plan_accuracy": round(sum(1 for r in rows if r["ok"]) / n, 3) if n else None,
        "arabic_accuracy": round(sum(1 for r in by_lang["ar"] if r["ok"]) / len(by_lang["ar"]), 3) if by_lang["ar"] else None,
        "english_accuracy": round(sum(1 for r in by_lang["en"] if r["ok"]) / len(by_lang["en"]), 3) if by_lang["en"] else None,
        "fast_path_hit_rate": round(sum(1 for r in rows if r["fast_hit"]) / n, 3) if n else None,
        "llm_calls": sum(1 for r in rows if r["llm_used"]),
        "wrong_op": sum(1 for r in rows if r.get("op_ok") is False),
        "wrong_params": sum(1 for r in rows if r.get("op_ok") and r.get("params_ok") is False),
        "no_plan": sum(1 for r in rows if r.get("reason") == "no plan"),
        "llm_seconds_p50": _pct([r["llm_seconds"] for r in rows if r["llm_seconds"]], 0.5),
        "llm_seconds_p95": _pct([r["llm_seconds"] for r in rows if r["llm_seconds"]], 0.95),
        "prompt_tokens": sum((r["usage"] or {}).get("prompt_tokens", 0) for r in rows),
        "completion_tokens": sum((r["usage"] or {}).get("completion_tokens", 0) for r in rows),
        "by_gold_op": {
            op: {
                "n": len(sel),
                "ok": sum(1 for r in sel if r["ok"]),
            }
            for op in sorted({r["gold_op"] for r in rows})
            for sel in [[r for r in rows if r["gold_op"] == op]]
        },
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
