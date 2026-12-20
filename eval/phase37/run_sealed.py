"""Run the sealed set exactly once, reporting aggregates only.

The sealed questions (no expected answers) live in the working tree; the
expected answers are read from outside it. This runner never prints expected
answers, answer text or per-question details - only counts and category
aggregates.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(HERE / "sealed_questions.jsonl"))
    ap.add_argument(
        "--expected",
        default=os.environ.get("SEALED_EXPECTED", "D:/backups/sealed_phase37/sealed_expected.json"),
    )
    ap.add_argument("--results", default=str(HERE / "sealed_results.json"))
    args = ap.parse_args()

    sys.path.insert(0, str(HERE.parents[0] / "ssb"))
    from run_inventory_eval import _score  # noqa: E402 - the shared scorer

    from app.core.settings import Settings
    from app.db.session import get_engine
    from app.services.storage import LocalStorage
    from app.ssb.query import compute
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker
    from app.db.models import Role

    questions = [
        json.loads(x)
        for x in Path(args.questions).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]
    expected = json.loads(Path(args.expected).read_text(encoding="utf-8"))
    settings = Settings()
    session = sessionmaker(bind=get_engine(settings))()
    role = session.scalar(select(Role).where(Role.name == "chat_user"))
    storage = LocalStorage(settings.storage_root)
    results = []
    for q in questions:
        item = {**q, **expected.get(q["id"], {})}
        r = compute(q["question"], q.get("lang", "en"), [role.id], session, storage)
        scored = _score(item, r)
        results.append({"category": q["category"], "passed": scored["passed"]})
    by_cat: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "passed": 0})
    for r in results:
        by_cat[r["category"]]["n"] += 1
        by_cat[r["category"]]["passed"] += int(r["passed"])
    summary = {
        "n": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "by_category": {k: dict(v) for k, v in sorted(by_cat.items())},
        "failed_categories": Counter(
            r["category"] for r in results if not r["passed"]
        ),
    }
    summary["failed_categories"] = dict(summary["failed_categories"])
    results_path = Path(args.results)
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
