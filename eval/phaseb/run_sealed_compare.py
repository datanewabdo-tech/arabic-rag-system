"""Run the sealed set against several builds in one session (read-only).

The same questions, role set and scoring are used for every build; the only
difference is ``PYTHONPATH`` (which package of ``app`` is imported). Each build
is run in a separate process by the caller so that no module can leak between
builds.

    python eval/phaseb/run_sealed_compare.py --label 1.0.4 --dataset sealed_v2.jsonl

Writes eval/phaseb/results/sealed_compare_<label>.json.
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--dataset", default="sealed_v2.jsonl")
    args = ap.parse_args()
    path = HERE / args.dataset
    settings = Settings()
    pipeline = production_services(settings).pipeline()
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as s:
        roles = list(s.scalars(select(Role.id)))
        doc_ids = {d.title: str(d.id) for d in s.scalars(select(Document))}
    items = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    out: list[dict[str, Any]] = []
    for item in items:
        t0 = time.perf_counter()
        try:
            ans = pipeline.answer(item["question"], roles)
        except Exception as exc:  # noqa: BLE001
            out.append({**item, "answer": "", "passed": False, "checks": [],
                        "failed_checks": [f"exception: {exc}"], "seconds": 0.0,
                        "not_found": False, "route": None, "pages": []})
            print(f"[FAIL] {item['id']} exception {exc}", flush=True)
            continue
        r = score(item, ans, time.perf_counter() - t0, doc_ids)
        r.update({"category": item.get("category"), "lang": item.get("lang")})
        out.append(r)
        print(f"[{'PASS' if r['passed'] else 'FAIL'}] {r['id']} route={r['route']} "
              f"nf={r['not_found']} {r['seconds']}s pages={r['pages']} "
              f"failed={r['failed_checks']}", flush=True)
    lat = sorted(r["seconds"] for r in out)
    by_cat: dict[str, dict[str, int]] = {}
    for r in out:
        b = by_cat.setdefault(r.get("category") or "?", {"n": 0, "passed": 0})
        b["n"] += 1
        b["passed"] += int(bool(r["passed"]))
    payload = {
        "summary": {
            "label": args.label,
            "model": pipeline.model_label,
            "pythonpath": sys.path[0],
            "total": len(out),
            "passed": sum(1 for r in out if r["passed"]),
            "pass_rate": round(sum(1 for r in out if r["passed"]) / len(out), 3) if out else None,
            "p50_s": round(statistics.median(lat), 2) if lat else None,
            "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
            "max_s": max(lat) if lat else None,
            "by_category": by_cat,
        },
        "results": out,
    }
    outp = HERE / "results" / f"sealed_compare_{args.label}.json"
    outp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY " + json.dumps(payload["summary"], ensure_ascii=False))
    print("written", outp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
