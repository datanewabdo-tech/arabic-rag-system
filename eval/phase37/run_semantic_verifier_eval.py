"""WS3: measure the deterministic verifier and a strict Qwen judge on labeled claims.

The dataset (verifier_labeled.jsonl) was written independently of both
verifiers: each claim has evidence passages and a gold label
(SUPPORTED / UNSUPPORTED / CONTRADICTED / UNCERTAIN).

The judge is the already-loaded Qwen3-8B-AWQ (no second model, no extra VRAM),
prompted for one strict JSON label. This is an offline measurement: it changes
no runtime configuration.

    python eval/phase37/run_semantic_verifier_eval.py --results results/semantic_verifier.json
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
LABELS = ("SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "UNCERTAIN")
_WORST = {"SUPPORTED": 0, "UNCERTAIN": 1, "UNSUPPORTED": 2, "CONTRADICTED": 3}

PROMPT = """You are a strict evidence judge. Decide whether the CLAIM is supported by the EVIDENCE.
Labels:
SUPPORTED: the evidence entails the claim (paraphrase, translation or unit conversion is fine).
CONTRADICTED: the evidence states something incompatible (opposite, different number, date or entity).
UNCERTAIN: the evidence is related but does not settle the claim.
UNSUPPORTED: the evidence does not address the claim.
Reply with JSON only: {{"label": "SUPPORTED|UNSUPPORTED|CONTRADICTED|UNCERTAIN", "reason": "short"}}

CLAIM: {claim}
EVIDENCE:
{evidence}
"""


def judge(prompt: str) -> tuple[str, str, float]:
    from app.core.settings import get_settings

    s = get_settings()
    body = json.dumps(
        {
            "model": s.llm.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "max_tokens": 160,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    ).encode()
    req = urllib.request.Request(
        s.llm.base_url.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read())
    seconds = time.perf_counter() - t0
    text = (data["choices"][0]["message"]["content"] or "").strip()
    text = re.sub(r"^.*?</think>\s*", "", text, flags=re.S)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return "PARSE_ERROR", text[:120], seconds
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return "PARSE_ERROR", text[:120], seconds
    label = str(obj.get("label", "")).upper()
    return (label if label in LABELS else "PARSE_ERROR"), str(obj.get("reason", ""))[:200], seconds


def deterministic(claim: str, evidence: list[str]) -> str:
    from app.evidence.model import EvidenceLedger, FactType, Provenance
    from app.evidence.verify import verify_answer

    led = EvidenceLedger()
    for i, passage in enumerate(evidence):
        led.add(
            FactType.OBSERVED,
            f"source {i + 1}",
            "passage",
            passage,
            provenance=Provenance(dataset="eval", file_name=f"source_{i + 1}"),
        )
    result = verify_answer(claim, led, source_count=len(evidence))
    if not result.checks:
        return "SUPPORTED"
    if result.ok:
        return "SUPPORTED"
    verdicts = [c.verdict or "UNSUPPORTED" for c in result.unsupported]
    return max(verdicts, key=lambda v: _WORST.get(v, 0))


def metrics(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    def block(sel: list[dict[str, Any]]) -> dict[str, Any]:
        if not sel:
            return {"n": 0}
        correct = sum(1 for r in sel if r[key] == r["gold"])
        false_approvals = sum(1 for r in sel if r["gold"] != "SUPPORTED" and r[key] == "SUPPORTED")
        false_refusals = sum(1 for r in sel if r["gold"] == "SUPPORTED" and r[key] != "SUPPORTED")
        lat = sorted(r[f"{key}_seconds"] for r in sel if f"{key}_seconds" in r)
        return {
            "n": len(sel),
            "accuracy": round(correct / len(sel), 3),
            "false_approvals": false_approvals,
            "false_refusals": false_refusals,
            "p50_s": round(lat[len(lat) // 2], 3) if lat else None,
            "p95_s": round(lat[min(len(lat) - 1, int(0.95 * (len(lat) - 1)))], 3) if lat else None,
            "confusion": {
                f"{g}->{p}": c
                for g in LABELS
                for p in LABELS
                for c in [sum(1 for r in sel if r["gold"] == g and r[key] == p)]
                if c
            },
        }

    return {
        "overall": block(rows),
        "by_language": {
            lang: block([r for r in rows if r["lang"] == lang]) for lang in ("ar", "en")
        },
        "by_gold": {label: block([r for r in rows if r["gold"] == label]) for label in LABELS},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(HERE / "verifier_labeled.jsonl"))
    ap.add_argument("--results", default=str(HERE / "results" / "semantic_verifier.json"))
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    items = [
        json.loads(line)
        for line in Path(args.dataset).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.limit:
        items = items[: args.limit]
    rows = []
    for it in items:
        det = deterministic(it["claim"], it["evidence"])
        evidence = "\n".join(f"- {p}" for p in it["evidence"])
        label, reason, seconds = judge(PROMPT.format(claim=it["claim"], evidence=evidence))
        rows.append(
            {
                "id": it["id"],
                "lang": it["lang"],
                "gold": it["gold"],
                "deterministic": det,
                "judge": label,
                "judge_reason": reason,
                "judge_seconds": seconds,
            }
        )
        print(
            f"[{it['id']}] gold={it['gold']} det={det} judge={label} {seconds:.2f}s",
            flush=True,
        )
    payload = {
        "n": len(rows),
        "method": {
            "judge": "already-loaded Qwen3-8B-AWQ, strict JSON prompt, temperature 0",
            "deterministic": "app.evidence.verify.verify_answer verdicts (heuristic classes)",
            "gold": "hand-written from the evidence, independent of both verifiers",
        },
        "deterministic": metrics(rows, "deterministic"),
        "judge": metrics(rows, "judge"),
        "rows": rows,
    }
    out = Path(args.results)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(
        "SUMMARY "
        + json.dumps(
            {k: payload[k]["overall"] for k in ("deterministic", "judge")}, ensure_ascii=False
        )
    )
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
