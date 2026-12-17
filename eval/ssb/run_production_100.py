"""Run the 100-question SSB production evaluation and grade it.

    python eval/ssb/run_production_100.py --dataset production_100_questions.jsonl \
        --label production_100

Every question goes through the real pipeline with the ``chat_user`` role (the
authorized evaluation account). Machine-checkable items are graded
automatically; items marked ``"review": "manual"`` need a human verdict in
``production_100_review.json`` (``{"id": {"verdict": "correct", "reason": ...}}``).
The report never counts an unreviewed manual item as correct.

Read-only for documents and indexes; writes one JSON and one Markdown report.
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
from app.core.language import detect_language
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.generation.answer_state import strip_notes
from run_ssb_eval import _score

HERE = Path(__file__).parent


def _with_language(item: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    if not item.get("check_language"):
        return result
    body = strip_notes(result.get("answer") or "")
    got = detect_language(body)
    result["checks"].append({"name": f"language:{item['lang']}", "ok": got == item["lang"]})
    result["detected_language"] = got
    result["passed"] = all(c["ok"] for c in result["checks"])
    return result


def _load_review(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _summarize(
    items: list[dict[str, Any]], results: list[dict[str, Any]], review: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    by_id = {r["id"]: r for r in results}
    manual = [i for i in items if i.get("review") == "manual"]
    auto = [i for i in items if i.get("review") != "manual"]
    auto_passed = sum(1 for i in auto if by_id[i["id"]]["passed"])
    verdicts = {i["id"]: review.get(i["id"], {}).get("verdict") for i in manual}
    correct = sum(1 for v in verdicts.values() if v == "correct")
    incorrect = sum(1 for v in verdicts.values() if v == "incorrect")
    pending = sum(1 for v in verdicts.values() if v not in {"correct", "incorrect"})
    overrides = sum(
        1
        for i in auto
        if review.get(i["id"], {}).get("verdict") == "incorrect" and by_id[i["id"]]["passed"]
    )
    recovered = sum(
        1
        for i in auto
        if not by_id[i["id"]]["passed"]
        and review.get(i["id"], {}).get("verdict") == "correct"
    )
    reviewed_total = len(auto) + len(manual) - pending
    overall = auto_passed - overrides + recovered + correct
    lat = sorted(r["seconds"] for r in results if r.get("seconds") is not None)
    return {
        "n": len(items),
        "auto_items": len(auto),
        "auto_passed": auto_passed,
        "auto_failed": len(auto) - auto_passed,
        "manual_items": len(manual),
        "manual_correct": correct,
        "manual_incorrect": incorrect,
        "manual_pending": pending,
        "auto_overridden_incorrect": overrides,
        "auto_recovered_correct": recovered,
        "overall_correct": overall,
        "overall_reviewed": reviewed_total,
        "overall_rate_reviewed": round(overall / reviewed_total, 3) if reviewed_total else None,
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
    }


def _markdown(summary: dict[str, Any], results: list[dict[str, Any]]) -> str:
    lines = [
        "# SSB production 100-question evaluation",
        "",
        "| Metric | Value |",
        "|---|---|",
    ]
    for key in (
        "n",
        "auto_items",
        "auto_passed",
        "auto_failed",
        "manual_items",
        "manual_correct",
        "manual_incorrect",
        "manual_pending",
        "auto_overridden_incorrect",
        "auto_recovered_correct",
        "overall_correct",
        "overall_reviewed",
        "overall_rate_reviewed",
        "p50_s",
        "p95_s",
    ):
        lines.append(f"| {key} | {summary[key]} |")
    lines += ["", "## Failures and manual items", ""]
    for r in results:
        if r["passed"] and r.get("verdict") != "incorrect":
            continue
        failed = [c["name"] for c in r["checks"] if not c["ok"]]
        lines.append(
            f"### {r['id']} ({r['category']}, {r['lang']}) - "
            f"auto={'pass' if r['passed'] else 'FAIL'} verdict={r.get('verdict') or '-'}"
        )
        lines.append("")
        lines.append(f"Q: {r['question']}")
        lines.append("")
        lines.append(f"Expected: {r.get('expected') or '-'}")
        lines.append("")
        lines.append(f"Answer: {(r.get('answer') or '')[:900]}")
        lines.append("")
        if failed:
            lines.append(f"Failed checks: {failed}")
            lines.append("")
        if r.get("verdict_reason"):
            lines.append(f"Review note: {r['verdict_reason']}")
            lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="production_100_questions.jsonl")
    ap.add_argument("--label", default="production_100")
    ap.add_argument("--review", default=str(HERE / "production_100_review.json"))
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()
    path = HERE / args.dataset
    items = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    review = _load_review(Path(args.review))
    out_path = HERE / "results" / f"ssb_eval_{args.label}.json"

    if args.report_only:
        payload = json.loads(out_path.read_text(encoding="utf-8"))
        results = payload["results"]
        for r in results:
            rv = review.get(r["id"], {})
            r["verdict"] = rv.get("verdict")
            r["verdict_reason"] = rv.get("reason")
    else:
        settings = Settings()
        pipeline = production_services(settings).pipeline()
        factory = sessionmaker(bind=get_engine(settings))
        with factory() as s:
            role = s.scalar(select(Role).where(Role.name == "chat_user"))
        if role is None:
            print("chat_user role not found", file=sys.stderr)
            return 2
        roles = [role.id]
        results = []
        for item in items:
            t0 = time.perf_counter()
            try:
                ans = pipeline.answer(item["question"], roles)
            except Exception as exc:  # noqa: BLE001
                results.append(
                    {
                        **{k: item.get(k) for k in ("id", "lang", "category", "question")},
                        "expected": item.get("expected"),
                        "answer": "",
                        "checks": [],
                        "passed": False,
                        "exception": f"{type(exc).__name__}: {exc}",
                        "seconds": 0.0,
                    }
                )
                print(f"[FAIL] {item['id']} exception {exc}", flush=True)
                continue
            r = _with_language(item, _score(item, ans))
            r["seconds"] = round(time.perf_counter() - t0, 2)
            r["manual"] = item.get("review") == "manual"
            rv = review.get(item["id"], {})
            r["verdict"] = rv.get("verdict")
            r["verdict_reason"] = rv.get("reason")
            results.append(r)
            print(
                f"[{'PASS' if r['passed'] else 'FAIL'}] {r['id']} {r.get('route')} "
                f"nf={r.get('not_found')} {r['seconds']}s "
                f"failed={[c['name'] for c in r['checks'] if not c['ok']]}",
                flush=True,
            )

    summary = _summarize(items, results, review)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    md = out_path.with_suffix(".md")
    md.write_text(_markdown(summary, results), encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {out_path} and {md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
