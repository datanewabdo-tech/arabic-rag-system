"""Run SSB evaluation questions through the real pipeline as ``chat_user``.

    python eval/ssb/run_ssb_eval.py --dataset questions.jsonl --label pilot
    python eval/ssb/run_ssb_eval.py --dataset sealed.jsonl --label sealed

Each item is answered by the production pipeline (retrieval + generation, the
same services as the chat API) with only the ``chat_user`` role, and scored on
machine-checkable expectations: required phrases, required numbers (the shared
number matcher), forbidden phrases, abstention and expected evidence.

Expected values are computed from the source data (fixes.csv, documents.jsonl),
never written by the LLM. The sealed file is never used to tune the code.

Read-only for documents and indexes; writes one JSON per run.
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
from app.db.models import Role
from app.db.session import get_engine
from app.evaluation.numbermatch import phrase_present, present
from app.generation.answer_state import strip_notes

HERE = Path(__file__).parent
REFUSALS = (
    "not found",
    "not mentioned",
    "not specified",
    "not stated",
    "no information",
    "no data",
    "cannot be determined",
    "لم يتم العثور",
    "غير موجود",
    "لا يذكر",
    "لم يرد",
    "لا تتوفر",
)
#: Honest, evidence-based answers that the refusal-only check wrongly rejected
#: (Phase 3.1.1C). Each set must be present in full, in one language.
EVIDENCE_STATES = {
    "cause_not_recorded": (
        ("cause: not recorded", "not evidence of intent", "gaps over 6 h"),
        ("السبب: غير مسجل", "ليس دليلًا على نية", "فجوات تتجاوز 6 ساعات"),
    ),
    "out_of_coverage": (
        ("historical ais data, not a live feed", "outside its coverage", "coverage"),
        ("بيانات AIS تاريخية وليست بثًا مباشرًا", "خارج التغطية", "التغطية المتاحة"),
    ),
}


def _evidence_state(body: str) -> str | None:
    """The explicit evidence state of an answer, if it states one completely."""
    low = " ".join(body.split()).lower()
    for name, languages in EVIDENCE_STATES.items():
        if any(all(p.lower() in low for p in phrases) for phrases in languages):
            return name
    return None


def _score(item: dict[str, Any], ans: Any) -> dict[str, Any]:
    body = strip_notes(ans.text or "")
    low = " ".join(body.split()).lower()
    checks: list[dict[str, Any]] = []
    for phrase in item.get("must_contain") or []:
        checks.append(
            {
                "name": f"contain:{phrase}",
                "ok": phrase_present(phrase, body) or phrase.lower() in low,
            }
        )
    for n in item.get("must_numbers") or []:
        checks.append({"name": f"number:{n}", "ok": present(n, body)})
    for phrase in item.get("must_not_contain") or []:
        checks.append({"name": f"not:{phrase}", "ok": phrase.lower() not in low})
    if item.get("expect_not_found"):
        refusal = any(p in low for p in REFUSALS)
        state = _evidence_state(body)
        checks.append(
            {"name": "not_found", "ok": bool(ans.not_found) or refusal or state is not None}
        )
        if state is not None:
            checks.append({"name": f"evidence_state:{state}", "ok": True})
    elif item.get("expect_non_empty", True):
        checks.append({"name": "non_empty", "ok": bool(body.strip())})
    labels = " ".join(f"{s.file_name} {s.label()}" for s in ans.sources or []).lower()
    for evidence in item.get("expected_evidence") or []:
        checks.append({"name": f"evidence:{evidence}", "ok": evidence.lower() in labels})
    any_evidence = item.get("expected_evidence_any") or []
    if any_evidence:
        checks.append(
            {
                "name": f"evidence_any:{any_evidence}",
                "ok": any(e.lower() in labels for e in any_evidence),
            }
        )
    return {
        "id": item["id"],
        "lang": item.get("lang", ""),
        "category": item.get("category", ""),
        "question": item["question"],
        "expected": item.get("expected", ""),
        "answer": body,
        "raw_answer": ans.text,
        "not_found": bool(ans.not_found),
        "route": ans.route,
        "pages": sorted({s.page for s in (ans.sources or []) if s.page}),
        "sources": [f"[{s.n}] {s.file_name} {s.label()}" for s in ans.sources or []],
        "checks": checks,
        "passed": all(c["ok"] for c in checks) if checks else bool(body.strip()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="questions.jsonl")
    ap.add_argument("--label", default="run")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    path = HERE / args.dataset
    settings = Settings()
    pipeline = production_services(settings).pipeline()
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as s:
        role = s.scalar(select(Role).where(Role.name == "chat_user"))
    if role is None:
        print("chat_user role not found", file=sys.stderr)
        return 2
    roles = [role.id]
    items = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    if args.only:
        keep = {x.strip() for x in args.only.split(",") if x.strip()}
        items = [x for x in items if x["id"] in keep]
    out: list[dict[str, Any]] = []
    for item in items:
        t0 = time.perf_counter()
        try:
            ans = pipeline.answer(item["question"], roles)
        except Exception as exc:  # noqa: BLE001
            out.append(
                {
                    **item,
                    "answer": "",
                    "passed": False,
                    "exception": f"{type(exc).__name__}: {exc}",
                    "checks": [],
                    "seconds": 0.0,
                }
            )
            print(f"[FAIL] {item['id']} exception {exc}", flush=True)
            continue
        r = _score(item, ans)
        r["seconds"] = round(time.perf_counter() - t0, 2)
        out.append(r)
        print(
            f"[{'PASS' if r['passed'] else 'FAIL'}] {r['id']} {r['route']} "
            f"nf={r['not_found']} {r['seconds']}s failed="
            f"{[c['name'] for c in r['checks'] if not c['ok']]}",
            flush=True,
        )
    lat = sorted(r["seconds"] for r in out if r.get("seconds") is not None)
    by_cat: dict[str, dict[str, int]] = {}
    for r in out:
        b = by_cat.setdefault(r.get("category") or "?", {"n": 0, "passed": 0})
        b["n"] += 1
        b["passed"] += int(bool(r["passed"]))
    summary = {
        "label": args.label,
        "dataset": args.dataset,
        "n": len(out),
        "passed": sum(1 for r in out if r["passed"]),
        "rate": round(sum(1 for r in out if r["passed"]) / len(out), 3) if out else None,
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
        "by_category": by_cat,
    }
    payload = {"summary": summary, "results": out}
    outp = HERE / "results" / f"ssb_eval_{args.label}.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {outp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
