"""Readiness evaluation for abstention and completeness (Phase B).

Two separate item kinds, each scored by its own rule:

* abstention: the expected behaviour is a clear refusal, measured both as the
  pipeline's ``not_found`` flag and as an explicit refusal sentence. A stated
  forbidden value counts as a failure even when the flag is set.
* completeness: every requested component must be present. Numeric components
  use token-boundary matching (``eval/live_eval.py`` rules); textual components
  use the shared stem matcher.

    python eval/phaseb/run_readiness_eval.py --kind abstention --label 1.0.6
    python eval/phaseb/run_readiness_eval.py --kind completeness --label modified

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
from app.db.models import Document, Role
from app.db.session import get_engine
from app.evaluation.numbermatch import _same, forms, phrase_present, present

HERE = Path(__file__).parent
DATASETS = {
    "abstention": HERE / "readiness_abstention.jsonl",
    "completeness": HERE / "readiness_completeness.jsonl",
}

REFUSALS = (
    "not found",
    "not mentioned",
    "not specified",
    "not stated",
    "no information",
    "not available",
    "does not contain",
    "does not mention",
    "does not specify",
    "does not provide",
    "do not provide",
    "does not give",
    "do not give",
    "no data",
    "cannot be determined",
    "not in the available",
    "لم يتم العثور",
    "غير موجود",
    "لم يرد",
    "لا يتضمن",
    "لا تذكر",
    "لا يذكر",
    "لم تذكر",
    "لم يذكر",
    "لا تقدم",
    "لم تقدم",
    "غير متوفر",
    "لا تتوفر",
    "لا يمكن تحديد",
    "ليس في",
)


NOTE_PREFIXES = (
    "note: some numbers in the answer above",
    "note: the source page may be unreliable",
    "the table on page",
    "the table on sheet",
    "تنبيه: بعض الأرقام في الإجابة أعلاه",
    "تنبيه: قد تكون الصفحة المصدر غير موثوقة",
    "تعذّرت قراءة الجدول في الصفحة",
)


def _body(text: str) -> str:
    """Drop the pipeline's appended machine notes, keep only the answer body.

    The notes are warnings, not answers: counting a phrase such as "were not
    stated" inside a boilerplate note as an abstention would inflate the score.
    """
    paras = [p for p in (text or "").split("\n\n") if p.strip()]
    kept = [p for p in paras if not p.strip().lower().startswith(NOTE_PREFIXES)]
    return "\n\n".join(kept).strip()


def _norm(text: str) -> str:
    return " ".join((text or "").split()).lower()


def _year(value: str) -> bool:
    return len(value) == 4 and value.isdigit() and value[:2] in {"19", "20"}


def _num_present(value: str, text: str) -> bool:
    """Year-aware number match.

    ``القرار 2216 (2015)`` is a year in parentheses, but the shared matcher reads
    ``(2015)`` as -2015 (accounting negatives). For a four-digit year both signs
    are accepted; every other value keeps the strict rule.
    """
    if _year(value) and present(value, text):
        return True
    if _year(value):
        return any(_same(value, h.lstrip("+-")) for h in forms(text))
    return present(value, text)


def _score(item: dict[str, Any], ans: Any) -> dict[str, Any]:
    raw = ans.text or ""
    text = _body(raw)
    t = _norm(text)
    kind = item["kind"]
    checks: list[dict[str, Any]] = []
    if kind == "abstention":
        strict = bool(ans.not_found)
        refusal = any(p in t for p in REFUSALS)
        forbidden = item.get("forbidden", [])
        hits = [
            f
            for f in forbidden
            if (present(f, text) if any(ch.isdigit() for ch in f) else _norm(f) in t)
        ]
        checks = [
            {"name": "not_found_flag", "ok": strict},
            {"name": "explicit_refusal", "ok": refusal},
            {"name": "no_forbidden_value", "ok": not hits, "detail": str(hits)},
            {"name": "has_answer_body", "ok": bool(text)},
        ]
        passed = (strict or refusal) and not hits and bool(text)
    else:
        missing_numbers = [n for n in item.get("numbers", []) if not _num_present(n, text)]
        missing_phrases = [p for p in item.get("phrases", []) if not phrase_present(p, text)]
        checks = [
            {"name": "answered", "ok": not ans.not_found},
            {"name": "numbers", "ok": not missing_numbers, "detail": str(missing_numbers)},
            {"name": "phrases", "ok": not missing_phrases, "detail": str(missing_phrases)},
        ]
        passed = not ans.not_found and not missing_numbers and not missing_phrases
    return {
        "id": item["id"],
        "kind": kind,
        "lang": item.get("lang", ""),
        "question": item["question"],
        "answer": text,
        "raw_answer": raw,
        "not_found": bool(ans.not_found),
        "route": getattr(ans, "route", None),
        "pages": sorted({s.page for s in (ans.sources or []) if s.page}),
        "checks": checks,
        "passed": passed,
        "missing": [c["detail"] for c in checks if not c["ok"] and c.get("detail")],
        "seconds": None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=sorted(DATASETS), required=True)
    ap.add_argument("--label", default="run")
    ap.add_argument("--dataset", default="")
    ap.add_argument("--only", default="", help="comma-separated item ids to run")
    args = ap.parse_args()
    path = Path(args.dataset) if args.dataset else DATASETS[args.kind]
    settings = Settings()
    pipeline = production_services(settings).pipeline()
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as s:
        roles = list(s.scalars(select(Role.id)))
        _ = list(s.scalars(select(Document)))
    items = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    if args.only:
        want = {x.strip() for x in args.only.split(",") if x.strip()}
        items = [x for x in items if x["id"] in want]
    out: list[dict[str, Any]] = []
    for item in items:
        t0 = time.perf_counter()
        try:
            ans = pipeline.answer(item["question"], roles)
        except Exception as exc:  # noqa: BLE001
            out.append({**item, "answer": "", "raw_answer": "", "passed": False, "exception": str(exc),
                        "checks": [], "missing": [], "seconds": 0.0})
            print(f"[FAIL] {item['id']} exception {exc}", flush=True)
            continue
        r = _score(item, ans)
        r["seconds"] = round(time.perf_counter() - t0, 2)
        out.append(r)
        extra = ""
        if item["kind"] == "abstention":
            extra = f" nf={r['not_found']} forbidden={[c['detail'] for c in r['checks'] if c['name'] == 'no_forbidden_value']}"
        else:
            extra = f" missing={r['missing']}"
        print(f"[{'PASS' if r['passed'] else 'FAIL'}] {r['id']} {r['route']} {r['seconds']}s{extra}", flush=True)
    lat = sorted(r["seconds"] for r in out if r.get("seconds") is not None)
    summary = {
        "label": args.label,
        "kind": args.kind,
        "n": len(out),
        "passed": sum(1 for r in out if r["passed"]),
        "rate": round(sum(1 for r in out if r["passed"]) / len(out), 3) if out else None,
        "strict_not_found": sum(1 for r in out if r["not_found"]) if args.kind == "abstention" else None,
        "explicit_refusal": sum(
            1 for r in out if any(c["name"] == "explicit_refusal" and c["ok"] for c in r["checks"])
        ) if args.kind == "abstention" else None,
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
        "by_lang": {},
    }
    for r in out:
        b = summary["by_lang"].setdefault(r["lang"], {"n": 0, "passed": 0})
        b["n"] += 1
        b["passed"] += int(r["passed"])
    payload = {"summary": summary, "results": out}
    out_path = HERE / "results" / f"readiness_{args.kind}_{args.label}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
