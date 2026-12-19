"""Validate VERIFIER_MODE=observe vs enforce on independent dev/validation sets.

Runs the full query pipeline in the candidate image, then scores the emitted
answer with an independent checker:

* expected answer checks from the frozen question file;
* lexical source support against the passages offered to the generator (not the
  evidence ledger used by the verifier);
* citation correctness against the emitted source list;
* sentences removed by enforce and whether they were independently supported;
* false approvals (verifier said ok while independent support failed);
* false refusals and abstention behaviour.

The lexical check is a proxy, not semantic entailment; the report says so.
"""

from __future__ import annotations

import copy
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

from pipeline_common import (
    HERE,
    citation_correct,
    build_pipeline,
    expected_checks,
    load_jsonl,
    source_support,
    split_sentences,
)

OUT = HERE / "results" / "verifier_eval.json"


def _verdict(item: dict[str, Any], ans: Any) -> dict[str, Any]:
    checks = expected_checks(item, ans)
    sent = split_sentences(ans.text or "")
    # A fixed refusal is an outcome, not a factual claim requiring passage support.
    support = (
        [{"supported": True, "reason": "abstention"}] * len(sent)
        if ans.not_found
        else [source_support(s, ans.sources or []) for s in sent]
    )
    bad = [s for s, v in zip(sent, support, strict=True) if not v["supported"]]
    return {
        "checks": checks,
        "expected_ok": all(checks.values()),
        "sentences": len(sent),
        "unsupported_sentences": bad,
        "citation": citation_correct(ans.text or "", ans.sources or []),
        "verification": ans.verification or {},
        "not_found": bool(ans.not_found),
        "answer_state": ans.answer_state,
        "text": ans.text or "",
        "source_names": [s.file_name for s in ans.sources or []],
    }


def _run_split(
    split: str, items: list[dict[str, Any]], pipe: Any, settings: Any, roles: list[int]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in items:
        settings.verifier_mode = "observe"
        t0 = time.perf_counter()
        obs = pipe.answer(item["question"], roles)
        obs_t = time.perf_counter() - t0
        obs_v = _verdict(item, obs)
        settings.verifier_mode = "enforce"
        t0 = time.perf_counter()
        enf = pipe.answer(item["question"], roles)
        enf_t = time.perf_counter() - t0
        enf_v = _verdict(item, enf)
        # Compare verifier effects on the SAME answer. Two independent pipeline
        # calls can legitimately choose different passages, which is not a
        # verifier-induced removal.
        from app.generation.pipeline import apply_verification

        local = apply_verification(copy.deepcopy(obs), item["question"], "enforce")
        local_v = _verdict(item, local)
        obs_sent = set(split_sentences(obs_v["text"]))
        local_sent = set(split_sentences(local_v["text"]))
        removed = []
        for sentence in obs_sent - local_sent:
            verdict = source_support(sentence, obs.sources or [])
            if verdict["supported"]:
                removed.append(sentence[:250])
        rows.append(
            {
                "id": item["id"],
                "split": split,
                "category": item.get("category", ""),
                "lang": item.get("lang", ""),
                "question": item["question"],
                "observe": obs_v,
                "enforce": enf_v,
                "observe_seconds": round(obs_t, 3),
                "enforce_seconds": round(enf_t, 3),
                "false_removals": removed,
                "supported_content_lost": [
                    k for k, v in obs_v["checks"].items() if v and not local_v["checks"].get(k)
                ],
                "false_approval": bool(
                    obs_v["verification"].get("ok")
                    and obs_v["unsupported_sentences"]
                ),
                "false_refusal": bool(
                    enf_v["not_found"]
                    and not item.get("expect_not_found")
                    and obs_v["expected_ok"]
                ),
            }
        )
        print(
            f"[{split}] {item['id']} obs={obs_v['expected_ok']} enf={enf_v['expected_ok']} "
            f"unsup={len(enf_v['unsupported_sentences'])} lost={len(rows[-1]['supported_content_lost'])}",
            flush=True,
        )
    return rows


def _aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    obs = [r["observe"] for r in rows]
    enf = [r["enforce"] for r in rows]
    obs_lat = sorted(r["observe_seconds"] for r in rows)
    enf_lat = sorted(r["enforce_seconds"] for r in rows)

    def pct(values: list[float], p: float) -> float:
        return round(values[min(len(values) - 1, int(p * (len(values) - 1)))], 3) if values else 0.0

    return {
        "n": len(rows),
        "observe_expected_pass": sum(1 for x in obs if x["expected_ok"]),
        "enforce_expected_pass": sum(1 for x in enf if x["expected_ok"]),
        "observe_unsupported_sentences": sum(len(x["unsupported_sentences"]) for x in obs),
        "enforce_unsupported_sentences": sum(len(x["unsupported_sentences"]) for x in enf),
        "unsupported_claim_survival": round(
            sum(len(x["unsupported_sentences"]) for x in enf)
            / max(1, sum(len(x["unsupported_sentences"]) for x in obs)),
            3,
        ),
        "supported_content_loss_rows": sum(1 for r in rows if r["supported_content_lost"]),
        "false_removal_rows": sum(1 for r in rows if r["false_removals"]),
        "false_removals": sum(len(r["false_removals"]) for r in rows),
        "false_approvals": sum(1 for r in rows if r["false_approval"]),
        "false_refusals": sum(1 for r in rows if r["false_refusal"]),
        "citation_ok_observe": sum(1 for x in obs if x["citation"]["ok"]),
        "citation_ok_enforce": sum(1 for x in enf if x["citation"]["ok"]),
        "verifier_ok_observe": sum(1 for x in obs if x["verification"].get("ok")),
        "verifier_ok_enforce": sum(1 for x in enf if x["verification"].get("ok")),
        "not_found_observe": sum(1 for x in obs if x["not_found"]),
        "not_found_enforce": sum(1 for x in enf if x["not_found"]),
        "p50_observe_s": pct(obs_lat, 0.5),
        "p95_observe_s": pct(obs_lat, 0.95),
        "p99_observe_s": pct(obs_lat, 0.99),
        "p50_enforce_s": pct(enf_lat, 0.5),
        "p95_enforce_s": pct(enf_lat, 0.95),
        "p99_enforce_s": pct(enf_lat, 0.99),
    }


def main() -> int:
    from app.core.settings import Settings

    settings = Settings()
    settings.corrective_retrieval_mode = "off"
    pipe, _, roles = build_pipeline(settings)
    dev = load_jsonl(HERE / "development_questions.jsonl")
    val = load_jsonl(HERE / "validation_questions.jsonl")
    dev_rows = _run_split("development", dev, pipe, settings, roles)
    val_rows = _run_split("validation", val, pipe, settings, roles)
    payload = {
        "candidate": os.environ.get("RAG_CANDIDATE", "unknown"),
        "method": {
            "source_support": "lexical proxy: all numbers and >=50% content tokens in one emitted passage",
            "note": "source support is computed outside the application verifier/evidence ledger",
        },
        "development": _aggregate(dev_rows),
        "validation": _aggregate(val_rows),
        "combined": _aggregate(dev_rows + val_rows),
        "by_language": {
            lang: _aggregate([r for r in dev_rows + val_rows if r["lang"] == lang])
            for lang in sorted({r["lang"] for r in dev_rows + val_rows})
        },
        "rows": dev_rows + val_rows,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("SUMMARY " + json.dumps({k: payload[k] for k in ("development", "validation", "combined")}, ensure_ascii=False))
    print(f"written {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
