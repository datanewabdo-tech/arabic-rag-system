# ruff: noqa: E501
"""End-to-end live evaluation on the real corpus with the production model.

Runs inside the API container (or any host with the backend installed), uses the
same ``production_services`` wiring as the chat API (Qwen3-8B-AWQ, thinking
disabled), and scores each question against machine-checkable expectations.

    python eval/live_eval.py --label baseline
    # writes /tmp/live_eval_<label>.json and prints a summary

Nothing is written to the application database: answers are generated exactly
as for a user, but no conversation or message is persisted by this script.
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

from app.core.settings import Settings
from app.db.models import Document, Role
from app.evaluation.numbermatch import present
from app.generation.safety import numbers

DATASET = Path(__file__).parent / "live" / "dataset.jsonl"


def _norm(text: str) -> str:
    return " ".join((text or "").split()).lower()


def _num_set(text: str) -> set[str]:
    return set(numbers(text))


def _num_match(want: str, have: set[str]) -> bool:
    """Exact token match, or numeric equality (1000 == 1000.00, 1.2 == 1.20)."""
    if want in have:
        return True
    try:
        target = float(want.replace(",", ""))
    except ValueError:
        return False
    for h in have:
        try:
            if float(h.replace(",", "")) == target:
                return True
        except ValueError:
            continue
    return False


def _pages(ans: Any) -> list[int]:
    return sorted({s.page for s in (ans.sources or []) if s.page})


def _sheets(ans: Any) -> list[str]:
    return sorted({s.sheet for s in (ans.sources or []) if s.sheet})


def _files(ans: Any) -> list[str]:
    return sorted({s.file_name for s in (ans.sources or []) if s.file_name})


def score(item: dict[str, Any], ans: Any, seconds: float, doc_ids: dict[str, str] | None = None) -> dict[str, Any]:
    text = ans.text or ""
    t = _norm(text)
    have = _num_set(text)
    pages, sheets, files = _pages(ans), _sheets(ans), _files(ans)
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    if item.get("expect_not_found"):
        check("not_found", bool(ans.not_found), f"not_found={ans.not_found}")
    if item.get("expect_non_empty"):
        check("non_empty", bool(text.strip()), f"len={len(text)}")
        check("no_llm_error", not getattr(ans, "llm_error", None), str(getattr(ans, "llm_error", "") or ""))
    for want in item.get("must_numbers", []):
        check(f"number:{want}", present(want, text), f"have={sorted(have)[:20]}")
    any_nums = item.get("any_numbers", [])
    if any_nums:
        found = [n for n in any_nums if _num_match(n, have)]
        check(
            f"any_numbers:{item.get('min_any', 1)}",
            len(found) >= item.get("min_any", 1),
            f"found={found}",
        )
    for want in item.get("must_contain", []):
        check(f"contains:{want}", _norm(want) in t)
    any_contain = item.get("any_contain", [])
    if any_contain:
        found = [w for w in any_contain if _norm(w) in t]
        check("any_contain", bool(found), f"found={found}")
    for bad in item.get("must_not_contain", []):
        check(f"not_contains:{bad}", _norm(bad) not in t)
    forbidden = set(item.get("forbidden_pages", []))
    if forbidden:
        check("forbidden_pages", not (forbidden & set(pages)), f"cited={pages}")
    expected_pages = set(item.get("pages", []))
    if expected_pages and not ans.not_found:
        check("expected_page_cited", bool(expected_pages & set(pages)), f"cited={pages}")
    expected_sheets = set(item.get("sheets", []))
    if expected_sheets:
        check("expected_sheet_cited", bool(expected_sheets & set(sheets)), f"cited={sheets}")
    expected_docs = set(item.get("documents", []))
    if expected_docs and not item.get("expect_not_found"):
        wanted = {doc_ids.get(d, d) for d in expected_docs} if doc_ids else expected_docs
        have_docs = {s.document_id for s in (ans.sources or [])}
        check("expected_document_cited", bool(wanted & have_docs), f"cited={files}")

    return {
        "id": item["id"],
        "category": item.get("category", ""),
        "question": item["question"],
        "answer": text,
        "route": getattr(ans, "route", None),
        "not_found": bool(ans.not_found),
        "sql": getattr(ans, "sql", None),
        "pages": pages,
        "sheets": sheets,
        "files": files,
        "llm_error": getattr(ans, "llm_error", None),
        "seconds": round(seconds, 2),
        "checks": checks,
        "passed": all(c["ok"] for c in checks) if checks else bool(text.strip()),
        "failed_checks": [c["name"] for c in checks if not c["ok"]],
    }


def permission_probe(pipeline: Any, probe: dict[str, Any]) -> dict[str, Any]:
    settings = Settings()
    from sqlalchemy.orm import sessionmaker

    from app.db.session import get_engine

    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    with factory() as s:
        docs = {
            d.title: str(d.id)
            for d in s.scalars(select(Document))
            if d.title in set(probe["forbidden_documents"])
        }
    res = pipeline.retriever.search(probe["query"], probe["roles"], top_k=10)
    leaked = [h.file_name for h in res.hits if h.document_id in set(docs.values())]
    return {
        "id": probe["id"],
        "query": probe["query"],
        "roles": probe["roles"],
        "hits": len(res.hits),
        "not_found": res.not_found,
        "leaked": leaked,
        "passed": not leaked,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--dataset", default=str(DATASET))
    ap.add_argument("--out", default="")
    ap.add_argument("--only", default="")
    args = ap.parse_args(argv)

    from app.api.services import production_services

    settings = Settings()
    services = production_services(settings)
    pipeline = services.pipeline()
    from sqlalchemy.orm import sessionmaker

    from app.db.session import get_engine

    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    with factory() as s:
        role_ids = list(s.scalars(select(Role.id)))
        doc_ids = {d.title: str(d.id) for d in s.scalars(select(Document))}
    print(f"roles={role_ids} model={pipeline.model_label}", flush=True)

    items = [json.loads(line) for line in Path(args.dataset).read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.only:
        keep = set(args.only.split(","))
        items = [i for i in items if i["id"] in keep]
    results: list[dict[str, Any]] = []
    for item in items:
        if "probe" in item:
            r = permission_probe(pipeline, item["probe"])
            results.append(r)
            print(f"[{'PASS' if r['passed'] else 'FAIL'}] probe {r['id']} leaked={r['leaked']}", flush=True)
            continue
        t0 = time.perf_counter()
        try:
            ans = pipeline.answer(item["question"], role_ids)
        except Exception as exc:  # a crash is a result
            results.append(
                {
                    "id": item["id"],
                    "question": item["question"],
                    "answer": "",
                    "passed": False,
                    "failed_checks": ["exception"],
                    "exception": f"{type(exc).__name__}: {exc}",
                    "seconds": round(time.perf_counter() - t0, 2),
                }
            )
            print(f"[FAIL] {item['id']} exception {type(exc).__name__}: {exc}", flush=True)
            continue
        r = score(item, ans, time.perf_counter() - t0, doc_ids)
        results.append(r)
        print(
            f"[{'PASS' if r['passed'] else 'FAIL'}] {r['id']} route={r['route']} "
            f"nf={r['not_found']} {r['seconds']}s pages={r['pages']} failed={r['failed_checks']}",
            flush=True,
        )

    answered = [r for r in results if r.get("seconds") is not None]
    lat = sorted(r["seconds"] for r in answered)
    passed = sum(1 for r in results if r.get("passed"))
    summary = {
        "label": args.label,
        "model": pipeline.model_label,
        "total": len(results),
        "passed": passed,
        "pass_rate": round(passed / len(results), 3) if results else 0.0,
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": round(lat[int(0.95 * (len(lat) - 1))], 2) if lat else None,
        "max_s": max(lat) if lat else None,
        "by_category": {},
    }
    for r in results:
        c = r.get("category") or "probe"
        b = summary["by_category"].setdefault(c, {"n": 0, "passed": 0})
        b["n"] += 1
        b["passed"] += int(bool(r.get("passed")))
    out = {"summary": summary, "results": results}
    out_path = Path(args.out or f"/tmp/live_eval_{args.label}.json")
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nSUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
    print(f"written {out_path}", flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
