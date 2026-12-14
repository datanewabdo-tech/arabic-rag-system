"""Runner for the sealed held-out set (eval/heldout/dataset.jsonl).

Runs each question in English and in Arabic as a chat_user (role 4) against the
production pipeline, and scores: expected values, forbidden values, forbidden
claims (English answers), and the cited page (printed page mapped to the stored
PDF page from the verified table).

    python eval/heldout/run_heldout.py --label 1.0.6

Read-only with respect to documents and indexes. It never changes the dataset.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.models import Role
from app.db.session import get_engine
from app.generation.safety import numbers

HERE = Path(__file__).parent
#: Printed page -> stored PDF page, verified against the report (README table).
PAGE_MAP = {
    (26, "H01"): 33, (26, "H02"): 33, (26, "H03"): 33,
    (22, "H04"): 29, (23, "H05"): 30, (23, "H06"): 30,
    (22, "H07"): 28, (89, "H08"): 96, (89, "H09"): 96,
}


def norm(text: str) -> str:
    return " ".join((text or "").split()).lower()


def value_present(value: str, answer: str) -> bool:
    """A value is present when its numbers appear (language-independent) or the phrase does."""
    nums = numbers(value)
    if nums:
        have = set(numbers(answer))
        return all(n in have for n in nums)
    return norm(value) in norm(answer)


_PUNCT = ".,;:()[]{}«»\"'،؛؟!؟"


def _tokens(text: str) -> list[str]:
    """Normalised word tokens (digits unified, percent symbol, no edge punctuation)."""
    t = norm(text).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    t = t.replace("percent", "%").replace("٪", "%").replace("usd", "us$").replace("us $", "us$")
    out = []
    for w in t.split():
        w = w.strip(_PUNCT)
        if w:
            out.append(w)
    return out


def forbidden_present(value: str, answer: str) -> bool:
    """Exact confusion present as a contiguous token sequence.

    '5.2 million citizens' must not fire when the answer says '5.2 million
    households or 21 million citizens', and '5% of GDP' must not fire inside
    '0.5% of GDP': only the whole confusing phrase counts.
    """
    want, have = _tokens(value), _tokens(answer)
    if not want:
        return False
    n = len(want)
    return any(have[i : i + n] == want for i in range(len(have) - n + 1))


def score(item: dict[str, Any], answer: Any, lang: str) -> dict[str, Any]:
    text = answer.text or ""
    stored_page = PAGE_MAP.get((item["expected_page"], item["id"]))
    pages = sorted({s.page for s in (answer.sources or []) if s.page})
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    check("non_empty", bool(text.strip()))
    for v in item["expected_values"]:
        if numbers(v):
            check(f"expected:{v}", value_present(v, text))
        elif lang == "en":
            check(f"expected:{v}", value_present(v, text))
        else:
            check(f"expected:{v}", True, "not checked: text expected value in a translated answer")
    for v in item["forbidden_values"]:
        if lang == "en":
            check(f"forbidden:{v}", not forbidden_present(v, text))
        elif not any(ch.isalpha() for ch in v):
            check(f"forbidden:{v}", not value_present(v, text))
    if lang == "en":
        for c in item["forbidden_claims"]:
            check(f"claim:{c}", norm(c) not in norm(text))
    if stored_page is not None:
        check("expected_page", stored_page in pages, f"want {stored_page} cited={pages}")
    return {
        "id": item["id"],
        "lang": lang,
        "question": item["question_en"] if lang == "en" else item["question_ar"],
        "answer": text,
        "route": getattr(answer, "route", None),
        "not_found": bool(answer.not_found),
        "pages": pages,
        "expected_page_printed": item["expected_page"],
        "expected_page_pdf": stored_page,
        "checks": checks,
        "failed": [c["name"] for c in checks if not c["ok"]],
        "passed": all(c["ok"] for c in checks),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    args = ap.parse_args()
    settings = Settings()
    pipeline = production_services(settings).pipeline()
    factory = sessionmaker(bind=get_engine(settings))
    with factory() as s:
        roles = [r for r in s.scalars(select(Role.id)) if r == 4]  # chat_user
    items = [json.loads(x) for x in (HERE / "dataset.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    out = []
    for item in items:
        for lang in ("en", "ar"):
            q = item["question_en"] if lang == "en" else item["question_ar"]
            t0 = time.perf_counter()
            try:
                a = pipeline.answer(q, roles)
            except Exception as exc:  # noqa: BLE001
                out.append({"id": item["id"], "lang": lang, "question": q,
                            "answer": "", "passed": False, "failed": ["exception"],
                            "exception": f"{type(exc).__name__}: {exc}"})
                print(f"[FAIL] {item['id']}:{lang} exception {type(exc).__name__}: {exc}", flush=True)
                continue
            r = score(item, a, lang)
            r["seconds"] = round(time.perf_counter() - t0, 2)
            out.append(r)
            print(f"[{'PASS' if r['passed'] else 'FAIL'}] {item['id']}:{lang} "
                  f"route={r['route']} {r['seconds']}s pages={r['pages']} failed={r['failed']}", flush=True)
    lat = sorted(r["seconds"] for r in out if r.get("seconds"))
    summary = {
        "label": args.label,
        "model": pipeline.model_label,
        "roles": roles,
        "runs": len(out),
        "passed": sum(1 for r in out if r.get("passed")),
        "p50_s": round(statistics.median(lat), 2) if lat else None,
        "p95_s": lat[int(0.95 * (len(lat) - 1))] if lat else None,
        "by_lang": {
            k: {"n": sum(1 for r in out if r.get("lang") == k),
                "passed": sum(1 for r in out if r.get("lang") == k and r.get("passed"))}
            for k in ("en", "ar")
        },
    }
    path = HERE / "results" / f"heldout_{args.label}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"summary": summary, "results": out}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
