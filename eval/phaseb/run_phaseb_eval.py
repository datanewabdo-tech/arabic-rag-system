"""New independent Phase-B evaluation (sealed until the implementation was ready).

Runs eval/phaseb/dataset.jsonl against the production pipeline and reports the
metrics the Phase-B brief asks for separately. The scoring itself (values,
forbidden values, pages, not-found) is shared with eval/live_eval.py.

    python eval/phaseb/run_phaseb_eval.py --label 1.0.6
    python eval/phaseb/run_phaseb_eval.py --label modified   # with PYTHONPATH to the build under test

Read-only for documents and indexes; writes one results JSON + Markdown.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Document, Role
from app.db.session import get_engine

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from live_eval import score  # noqa: E402

DATASET = HERE / "dataset.jsonl"


def metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    """The eleven brief metrics, each computed from the saved per-item checks."""

    def frac(sel: list[dict[str, Any]]) -> float:
        return round(sum(1 for r in sel if r.get("passed")) / len(sel), 3) if sel else None

    def has(r: dict[str, Any], prefix: str) -> list[str]:
        return [c["name"] for c in r.get("checks", []) if c["name"].startswith(prefix)]

    numeric = [r for r in results if has(r, "number:") or has(r, "any_numbers:")]
    numeric_ok = [r for r in numeric if not any(not c["ok"] for c in r["checks"] if c["name"].startswith(("number:", "any_numbers:")))]
    forbidden_fail = [
        r for r in results if any(not c["ok"] for c in r.get("checks", []) if c["name"].startswith(("forbidden:", "claim:", "not_contains:")))
    ]
    page_items = [r for r in results if has(r, "expected_page")]
    text_items = [r for r in results if has(r, "any_contain") or has(r, "contains:")]
    abstain = [r for r in results if r.get("expect_not_found")]
    answered_when_should_abstain = [r for r in abstain if not r.get("not_found")]
    return {
        "1_overall_correctness": frac(results),
        "2_numerical_accuracy": round(len(numeric_ok) / len(numeric), 3) if numeric else None,
        "3_numerical_attribution": round(
            sum(1 for r in numeric if r in numeric_ok and r not in forbidden_fail) / len(numeric), 3
        ) if numeric else None,
        "4_citation_correctness": frac([r for r in page_items if not r.get("not_found")]),
        "5_page_reference_correctness": frac(page_items),
        "6_answer_completeness": frac(text_items),
        "7_arabic_accuracy": frac([r for r in results if r.get("lang") == "ar"]),
        "8_english_accuracy": frac([r for r in results if r.get("lang") == "en"]),
        "9_cross_lingual_accuracy": frac([r for r in results if r.get("cross_lingual")]),
        "10_correct_abstention": frac(abstain),
        "11_unsupported_confident_answers": len(answered_when_should_abstain) + len(set(map(id, forbidden_fail))),
        "n": len(results),
        "passed": sum(1 for r in results if r.get("passed")),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    settings = Settings()
    pipeline = production_services(settings).pipeline()
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as s:
        roles = list(s.scalars(select(Role.id)))
        doc_ids = {d.title: str(d.id) for d in s.scalars(select(Document))}
    items = [json.loads(x) for x in DATASET.read_text(encoding="utf-8").splitlines() if x.strip()]
    out: list[dict[str, Any]] = []
    for item in items:
        t0 = time.perf_counter()
        try:
            ans = pipeline.answer(item["question"], roles)
        except Exception as exc:  # noqa: BLE001
            out.append({**item, "answer": "", "passed": False, "exception": str(exc), "seconds": 0.0,
                        "checks": []})
            print(f"[FAIL] {item['id']} exception {exc}", flush=True)
            continue
        r = score(item, ans, time.perf_counter() - t0, doc_ids)
        r.update({"category": item.get("category"), "lang": item.get("lang"),
                  "cross_lingual": item.get("cross_lingual", False),
                  "expect_not_found": bool(item.get("expect_not_found"))})
        out.append(r)
        print(f"[{'PASS' if r['passed'] else 'FAIL'}] {r['id']} route={r['route']} "
              f"nf={r['not_found']} {r['seconds']}s pages={r['pages']} failed={r['failed_checks']}",
              flush=True)
    m = metrics(out)
    lat = sorted(r["seconds"] for r in out)
    payload = {
        "label": args.label,
        "model": pipeline.model_label,
        "summary": {**m, "p50_s": round(statistics.median(lat), 2) if lat else None,
                    "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None},
        "results": out,
    }
    path = Path(args.out or HERE / "results" / f"phaseb_{args.label}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY " + json.dumps(payload["summary"], ensure_ascii=False))
    print(f"written {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
