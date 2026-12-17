"""Run the deterministic SSB vessel/identifier inventory evaluation.

    python eval/ssb/run_inventory_eval.py --role chat_user --label inventory_chat_user

Calls the deterministic SSB layer (``app.ssb.query.compute``) directly - no
LLM, no vector search - with one real role, and scores machine-checkable
expectations: required phrases, numbers, regexes, forbidden text and
abstention. Expected values come from the stored source tables, never from the
answer under test.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.evaluation.numbermatch import phrase_present, present
from app.services.storage import LocalStorage
from app.ssb.query import compute

HERE = Path(__file__).parent


def _score(item: dict[str, Any], result: Any) -> dict[str, Any]:
    text = (result.text if result is not None else "") or ""
    low = " ".join(text.split()).lower()
    checks: list[dict[str, Any]] = []
    for phrase in item.get("must_contain") or []:
        checks.append(
            {
                "name": f"contain:{phrase}",
                "ok": phrase_present(phrase, text) or phrase.lower() in low,
            }
        )
    for number in item.get("must_numbers") or []:
        checks.append({"name": f"number:{number}", "ok": present(str(number), text)})
    for pattern in item.get("must_regex") or []:
        checks.append(
            {"name": f"regex:{pattern}", "ok": re.search(pattern, text, re.IGNORECASE) is not None}
        )
    for phrase in item.get("must_not_contain") or []:
        checks.append({"name": f"not:{phrase}", "ok": phrase.lower() not in low})
    if item.get("expect_not_found"):
        checks.append({"name": "not_found", "ok": result is None or not text.strip()})
    elif item.get("expect_non_empty", True):
        checks.append({"name": "non_empty", "ok": bool(text.strip())})
    return {
        "id": item["id"],
        "lang": item.get("lang", ""),
        "category": item.get("category", ""),
        "question": item["question"],
        "expected": item.get("expected", ""),
        "answer": text,
        "source": {
            "file": result.source_file if result is not None else "",
            "version": result.source_version if result is not None else "",
            "document": result.source_document if result is not None else "",
            "sheet": result.source_sheet if result is not None else "",
        },
        "checks": checks,
        "passed": all(c["ok"] for c in checks) if checks else bool(text.strip()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="inventory_questions.jsonl")
    ap.add_argument("--label", default="inventory")
    ap.add_argument("--role", default="chat_user")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    items = [
        json.loads(x)
        for x in (HERE / args.dataset).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]
    if args.only:
        keep = {x.strip() for x in args.only.split(",") if x.strip()}
        items = [i for i in items if i["id"] in keep]
    settings = Settings()
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as session:
        role = session.scalar(select(Role).where(Role.name == args.role))
        if role is None:
            raise SystemExit(f"role {args.role} not found")
        storage = LocalStorage(settings.storage_root)
        out = []
        for item in items:
            t0 = time.perf_counter()
            result = compute(item["question"], item.get("lang", "en"), [role.id], session, storage)
            scored = _score(item, result)
            scored["seconds"] = round(time.perf_counter() - t0, 2)
            out.append(scored)
            print(
                f"[{'PASS' if scored['passed'] else 'FAIL'}] {scored['id']} "
                f"{scored['seconds']}s failed={[c['name'] for c in scored['checks'] if not c['ok']]}",
                flush=True,
            )
    lat = sorted(r["seconds"] for r in out)
    by_cat: dict[str, dict[str, int]] = {}
    for r in out:
        bucket = by_cat.setdefault(r["category"], {"n": 0, "passed": 0})
        bucket["n"] += 1
        bucket["passed"] += int(bool(r["passed"]))
    summary = {
        "label": args.label,
        "dataset": args.dataset,
        "role": args.role,
        "n": len(out),
        "passed": sum(1 for r in out if r["passed"]),
        "rate": round(sum(1 for r in out if r["passed"]) / len(out), 3) if out else None,
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
        "by_category": by_cat,
    }
    payload = {"summary": summary, "results": out}
    outp = HERE / "results" / f"inventory_eval_{args.label}.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {outp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
