"""WS1.5/1.6: run a question-bank split through the full query pipeline and score it.

    python eval/ssb/question_bank/run_question_bank_eval.py \
        --dataset eval/ssb/question_bank/splits/development_questions.jsonl \
        --label qb_dev

Sealed runs add --expected (outside the tree) and store aggregates only.
Only records classified VERIFIED by validate_question_bank.py count in
accuracy; MISMATCH / UNVERIFIABLE / NOT_INGESTED are reported separately.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return round(values[min(len(values) - 1, int(p * (len(values) - 1)))], 2)


def _unsupported(answer: str, expected: Any, sources: list[Any]) -> tuple[int, int]:
    """(unsupported claim sentences, claim sentences) - a lexical proxy."""
    import re

    from scoring import numbers

    src = " ".join(getattr(s, "text", "") or "" for s in sources)
    src_nums = set(numbers(src))
    exp_nums = set(numbers(json.dumps(expected, ensure_ascii=False)))
    sentences = [s for s in re.split(r"(?<=[.!?؟])\s+|\n+", answer or "") if s.strip()]
    claims = [s for s in sentences if numbers(s)]
    bad = 0
    for s in claims:
        nums = set(numbers(s))
        if not nums <= (src_nums | exp_nums):
            bad += 1
    return bad, len(claims)


def _root_cause(row: dict[str, Any]) -> str:
    """Heuristic classification of a failed case (reported, never used to hide a failure)."""
    if row["passed"]:
        return ""
    if row.get("not_found") and not row.get("expect_not_found"):
        return "abstained_on_answerable"
    if not row.get("source_names"):
        return "no_source_retrieved"
    failed = row.get("failed") or []
    if any(k.startswith("citation") for k in failed):
        return "citation_marker_or_source"
    if not row.get("language_match", True):
        return "language"
    if any(
        k.startswith(("number", "count", "mmsi", "imo", "date", "vessel", "any", "path", "hours"))
        for k in failed
    ):
        return "answer_value"
    return "other"


def _markdown(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [
        f"# Question-bank evaluation - {summary['label']}",
        "",
        f"Dataset: `{summary['dataset']}` (sealed: {summary['sealed']}). Role: {summary['role']}.",
        "",
        "| Metric | Value |",
        "|---|---|",
    ]
    for key in (
        "n",
        "verified_n",
        "verified_accuracy",
        "arabic_accuracy",
        "english_accuracy",
        "citation_precision",
        "language_match_rate",
        "unsupported_claim_rate",
        "contamination_count",
        "parity_rate",
        "p50_s",
        "p95_s",
    ):
        lines.append(f"| {key} | {summary.get(key)} |")
    lines += ["", "By category:", "", "| Category | N | Passed | Rate |", "|---|---|---|---|"]
    for cat, val in summary.get("by_category", {}).items():
        lines.append(f"| {cat} | {val['n']} | {val['passed']} | {val['rate']} |")
    if rows:
        causes = Counter(_root_cause(r) for r in rows if not r["passed"])
        lines += ["", "Root causes of failures (heuristic):", ""]
        for cause, n in causes.most_common():
            lines.append(f"- {cause or 'passed'}: {n}")
        lines += [
            "",
            "## Failed cases",
            "",
            "| ID | Lang | Question | Failed checks | Answer (short) | Root cause |",
            "|---|---|---|---|---|---|",
        ]
        for r in rows:
            if r["passed"]:
                continue
            q = str(r.get("question") or r["id"]).replace("|", "\\|")[:80]
            ans = str(r.get("text", "")).replace("|", "\\|").replace("\n", " ")[:120]
            lines.append(
                f"| {r['id']} | {r['lang']} | {q} | {', '.join(r.get('failed') or [])} | {ans} | {_root_cause(r)} |"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(HERE / "splits" / "development_questions.jsonl"))
    ap.add_argument("--expected", default="", help="sealed expected JSON (outside the tree)")
    ap.add_argument("--label", default="qb")
    ap.add_argument("--role", default="chat_user")
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--report-only", default="", help="existing results JSON: write Markdown only")
    args = ap.parse_args()

    if args.report_only:
        payload = json.loads(Path(args.report_only).read_text(encoding="utf-8"))
        md = _markdown(payload["summary"], payload.get("rows") or [])
        out = Path(args.report_only).with_suffix(".md")
        out.write_text(md, encoding="utf-8")
        print(f"written {out}")
        return 0

    from sqlalchemy import select

    from app.api.services import production_services
    from app.core.language import detect_language
    from app.core.settings import Settings
    from app.db.models import Role
    from app.db.session import get_engine
    from sqlalchemy.orm import sessionmaker

    from scoring import score
    from validate_question_bank import Sources, verify

    expected_map: dict[str, Any] = {}
    if args.expected:
        expected_map = json.loads(Path(args.expected).read_text(encoding="utf-8"))
    items = [
        json.loads(line)
        for line in Path(args.dataset).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.expected:
        items = [it | expected_map[it["id"]] for it in items]
    if args.only:
        keep = {x.strip() for x in args.only.split(",") if x.strip()}
        items = [it for it in items if it["id"] in keep]
    if args.limit:
        items = items[: args.limit]

    src = Sources()
    settings = Settings()
    factory = sessionmaker(bind=get_engine(settings))
    pipe = production_services(settings).pipeline()
    with factory() as session:
        role = session.scalar(select(Role).where(Role.name == args.role))
        if role is None:
            raise SystemExit(f"role {args.role} not found")
        roles = [role.id]
    known_mmsi = set(src.by_mmsi)
    rows: list[dict[str, Any]] = []
    for it in items:
        status, _detail = verify(it, src)
        t0 = time.perf_counter()
        ans = pipe.answer(it["question"], roles)
        seconds = round(time.perf_counter() - t0, 3)
        not_ingested = it["category"] == "area_sweep_availability"
        scored = score(
            expected_values=it.get("expected_values"),
            answer=ans.text or "",
            question=it["question"],
            sources=list(ans.sources or []),
            source_evidence=it.get("source_evidence") or [],
            known_mmsi=known_mmsi,
            not_ingested_expected=not_ingested,
        )
        bad, claims = _unsupported(ans.text or "", it.get("expected_values"), list(ans.sources or []))
        rows.append(
            {
                "id": it["id"],
                "question": it["question"],
                "expect_not_found": bool(it.get("expect_not_found")),
                "category": it["category"],
                "lang": it["language"],
                "status": status,
                "route": getattr(ans, "route", ""),
                "not_found": bool(ans.not_found),
                "seconds": seconds,
                "timings_ms": getattr(ans, "timings_ms", {}) or {},
                "language_match": detect_language(ans.text or "") == it["language"],
                "unsupported_claims": bad,
                "claim_sentences": claims,
                "text": (ans.text or "")[:1000],
                "source_names": [getattr(s, "file_name", "") for s in ans.sources or []],
                **scored,
            }
        )
        print(
            f"[{it['id']}] {status} pass={scored['passed']} nf={ans.not_found} "
            f"lang={rows[-1]['language_match']} {seconds}s failed={scored['failed'][:6]}",
            flush=True,
        )
        if len(rows) % 25 == 0:
            print(f"... {len(rows)}/{len(items)}", flush=True)

    verified = [r for r in rows if r["status"] == "VERIFIED"]
    by_lang = {
        lang: [r for r in verified if r["lang"] == lang] for lang in ("ar", "en")
    }
    citation_rows = [r for r in rows if r.get("citation_supports_expected_source") is not None]
    # parity uses the underlying group key recomputed from the dataset records
    by_id = {it["id"]: it for it in items}
    group_members: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in verified:
        it = by_id[r["id"]]
        key = json.dumps([it["category"], it.get("expected_values")], sort_keys=True, ensure_ascii=False)
        group_members[key][r["lang"]].append(r)
    parity_groups = [g for g in group_members.values() if g.get("ar") and g.get("en")]
    parity_ok = sum(
        1
        for g in parity_groups
        if {r["passed"] for r in g["ar"]} == {r["passed"] for r in g["en"]}
    )
    summary = {
        "label": args.label,
        "dataset": Path(args.dataset).name,
        "sealed": bool(args.expected),
        "role": args.role,
        "n": len(rows),
        "status_counts": dict(Counter(r["status"] for r in rows)),
        "verified_n": len(verified),
        "verified_passed": sum(1 for r in verified if r["passed"]),
        "verified_accuracy": round(sum(1 for r in verified if r["passed"]) / len(verified), 3)
        if verified
        else None,
        "arabic_accuracy": round(sum(1 for r in by_lang["ar"] if r["passed"]) / len(by_lang["ar"]), 3)
        if by_lang["ar"]
        else None,
        "english_accuracy": round(sum(1 for r in by_lang["en"] if r["passed"]) / len(by_lang["en"]), 3)
        if by_lang["en"]
        else None,
        "by_category": {
            cat: {
                "n": len(sel),
                "passed": sum(1 for r in sel if r["passed"]),
                "rate": round(sum(1 for r in sel if r["passed"]) / len(sel), 3) if sel else None,
            }
            for cat in sorted({r["category"] for r in verified})
            for sel in [[r for r in verified if r["category"] == cat]]
        },
        "citation_precision": round(
            statistics.mean(
                [
                    r["citation_precision"]
                    for r in citation_rows
                    if r.get("citation_precision") is not None
                ]
                or [0.0]
            ),
            3,
        ),
        "citation_check_rows": len(citation_rows),
        "language_match_rate": round(
            sum(1 for r in rows if r["language_match"]) / len(rows), 3
        )
        if rows
        else None,
        "unsupported_claim_rate": round(
            sum(r["unsupported_claims"] for r in rows) / max(1, sum(r["claim_sentences"] for r in rows)),
            3,
        ),
        "contamination_count": sum(1 for r in rows if r["contaminated_mmsi"]),
        "parity_groups": len(parity_groups),
        "parity_rate": round(parity_ok / len(parity_groups), 3) if parity_groups else None,
        "p50_s": _pct([r["seconds"] for r in rows], 0.5),
        "p95_s": _pct([r["seconds"] for r in rows], 0.95),
        "p99_s": _pct([r["seconds"] for r in rows], 0.99),
        "stage_p50_ms": {},
        "stage_p95_ms": {},
    }
    stages: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        for k, v in (r["timings_ms"] or {}).items():
            stages[k].append(float(v))
    summary["stage_p50_ms"] = {k: _pct(v, 0.5) for k, v in sorted(stages.items())}
    summary["stage_p95_ms"] = {k: _pct(v, 0.95) for k, v in sorted(stages.items())}

    out = HERE.parent / "question_bank_derived" / "results"
    out.mkdir(parents=True, exist_ok=True)
    payload = {"summary": summary} if args.expected else {"summary": summary, "rows": rows}
    path = out / f"question_bank_{args.label}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    md = _markdown(summary, [] if args.expected else rows)
    path.with_suffix(".md").write_text(md, encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {path} and {path.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
