"""WS2: run the document-lane evaluation set through the full query pipeline.

    python eval/phase37/run_document_eval.py --questions document_development_questions.jsonl \
        --results results/document_dev.json --label doclane-dev

Sealed runs add ``--expected /sealed/document_sealed_expected.json`` and write
aggregates only: per-question answers are never stored or printed.

Metrics are computed here, outside the application: expected values come from
the corpus manifest (build_document_sets.py), not from an answer.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
import unicodedata
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent

from pipeline_common import source_support, split_sentences  # noqa: E402

NUM_RE = re.compile(r"\d[\d,\.]*")
CITE_RE = re.compile(r"\[(\d{1,3})\]")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_AR_MARKS = re.compile(r"[\u064b-\u0652\u0670\u0640]")


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(_AR_DIGITS)
    text = _AR_MARKS.sub("", text)
    for a in "أإآ":
        text = text.replace(a, "ا")
    return " ".join(text.replace("ى", "ي").replace("ة", "ه").lower().split())


def num_values(text: str) -> set[float]:
    out: set[float] = set()
    for raw in NUM_RE.findall(norm(text)):
        raw = raw.replace(",", "").rstrip(".")
        try:
            out.add(float(raw))
        except ValueError:
            continue
    return out


def _group_ok(group: list[str], text: str, text_nums: set[float]) -> bool:
    for alt in group:
        if norm(alt) in text:
            return True
        alt_nums = num_values(alt)
        if alt_nums and alt_nums <= text_nums:
            return True
    return False


def check(item: dict[str, Any], ans: Any) -> dict[str, Any]:
    text = ans.text or ""
    ntext = norm(text)
    nums = num_values(text)
    checks: dict[str, bool] = {}
    for n in item.get("must_numbers") or []:
        checks[f"number:{n}"] = float(str(n).replace(",", "")) in nums
    for group in item.get("must_contain_any") or []:
        checks["any:" + "|".join(group)] = _group_ok(group, ntext, nums)
    for bad in item.get("must_not_contain") or []:
        bad_nums = num_values(bad)
        hit = norm(bad) in ntext or bool(bad_nums and bad_nums <= nums)
        checks[f"not:{bad}"] = not hit
    abstained = bool(
        ans.not_found
        or getattr(ans, "answer_state", None)
        in ("not_retrieved", "missing_input", "out_of_coverage", "cause_not_recorded")
    )
    if item.get("expect_not_found"):
        checks["abstained"] = abstained
    else:
        checks["answered"] = not ans.not_found
    sources = [getattr(s, "file_name", "") or "" for s in ans.sources or []]
    expected = item.get("source_files") or []
    found = [f for f in expected if any(f.split("/")[-1] in s for s in sources)]
    if expected:
        checks["source_present"] = bool(found)
    markers = [int(x) for x in CITE_RE.findall(text)]
    checks["citations_valid"] = all(1 <= m <= len(sources) for m in markers)
    cited = [sources[m - 1] for m in markers if 1 <= m <= len(sources)]
    cite_ok = (
        None
        if not cited
        else sum(1 for s in cited if any(f.split("/")[-1] in s for f in expected)) / len(cited)
    )
    ranks = [i + 1 for i, s in enumerate(sources) if any(f.split("/")[-1] in s for f in expected)]
    unsupported = (
        []
        if abstained
        else [
            sent
            for sent in split_sentences(text)
            if not source_support(sent, ans.sources or [])["supported"]
        ]
    )
    return {
        "checks": checks,
        "passed": all(checks.values()),
        "abstained": abstained,
        "citation_precision": cite_ok,
        "source_recall": (len(found) / len(expected)) if expected else None,
        "source_mrr": (1.0 / min(ranks)) if ranks else 0.0,
        "unsupported_sentences": len(unsupported),
        "n_sentences": len(split_sentences(text)),
        "answer_chars": len(text),
        "n_sources": len(sources),
    }


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return round(values[min(len(values) - 1, int(p * (len(values) - 1)))], 3)


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def frac(sel: list[dict[str, Any]], key: str) -> float:
        return round(sum(1 for r in sel if r[key]) / len(sel), 3) if sel else 0.0

    lat = [r["seconds"] for r in rows]
    stages: dict[str, list[float]] = {}
    for r in rows:
        for k, v in (r.get("timings_ms") or {}).items():
            stages.setdefault(k, []).append(float(v))
    answered_expected = [r for r in rows if not r["expect_not_found"]]
    abstain_expected = [r for r in rows if r["expect_not_found"]]
    citation_rows = [r for r in rows if r["citation_precision"] is not None]
    return {
        "n": len(rows),
        "expected_pass": sum(1 for r in rows if r["passed"]),
        "expected_pass_rate": frac(rows, "passed"),
        "citation_precision": round(
            statistics.mean(r["citation_precision"] for r in citation_rows), 3
        )
        if citation_rows
        else None,
        "citation_validity": frac(rows, "citations_valid"),
        "language_match_rate": frac(rows, "language_match"),
        "source_hit_rate": round(
            sum(1 for r in rows if r["source_recall"])
            / max(1, sum(1 for r in rows if r["source_recall"] is not None)),
            3,
        ),
        "source_recall_mean": round(
            statistics.mean(
                [r["source_recall"] for r in rows if r["source_recall"] is not None] or [0.0]
            ),
            3,
        ),
        "source_mrr_mean": round(statistics.mean([r["source_mrr"] for r in rows]), 3),
        "correct_abstention": frac(abstain_expected, "abstained") if abstain_expected else None,
        "false_abstention": sum(1 for r in answered_expected if r["abstained"]),
        "unsupported_negative_answers": sum(1 for r in abstain_expected if not r["abstained"]),
        "unsupported_sentences": sum(r["unsupported_sentences"] for r in rows),
        "unsupported_sentence_rate": round(
            sum(r["unsupported_sentences"] for r in rows)
            / max(1, sum(r["n_sentences"] for r in rows)),
            3,
        ),
        "permission_leaks": sum(1 for r in rows if r["permission_leak"]),
        "p50_s": _pct(lat, 0.5),
        "p95_s": _pct(lat, 0.95),
        "p99_s": _pct(lat, 0.99),
        "stage_p50_ms": {k: _pct(v, 0.5) for k, v in sorted(stages.items())},
        "stage_p95_ms": {k: _pct(v, 0.95) for k, v in sorted(stages.items())},
        "by_language": {
            lang: {
                "n": len(sel),
                "passed": sum(1 for r in sel if r["passed"]),
                "rate": frac(sel, "passed"),
                "citation_precision": round(
                    statistics.mean(
                        [
                            r["citation_precision"]
                            for r in sel
                            if r["citation_precision"] is not None
                        ]
                        or [0.0]
                    ),
                    3,
                ),
                "language_match_rate": frac(sel, "language_match"),
            }
            for lang in sorted({r["lang"] for r in rows})
            for sel in [[r for r in rows if r["lang"] == lang]]
        },
        "by_category": {
            cat: {
                "n": len(sel),
                "passed": sum(1 for r in sel if r["passed"]),
                "rate": frac(sel, "passed"),
            }
            for cat in sorted({r["category"] for r in rows})
            for sel in [[r for r in rows if r["category"] == cat]]
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", required=True)
    ap.add_argument("--expected", default="", help="sealed expected JSON (outside the tree)")
    ap.add_argument("--results", required=True)
    ap.add_argument("--label", default="doclane")
    ap.add_argument("--only", default="", help="comma-separated ids")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    from sqlalchemy.orm import sessionmaker

    from app.core.language import detect_language
    from app.core.settings import Settings
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever
    from app.services.storage import LocalStorage

    if args.expected:
        expected = json.loads(Path(args.expected).read_text(encoding="utf-8"))
        items = []
        for line in Path(args.questions).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            q = json.loads(line)
            q.update(expected[q["id"]])
            items.append(q)
    else:
        items = [
            json.loads(line)
            for line in Path(args.questions).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    if args.only:
        wanted = set(args.only.split(","))
        items = [it for it in items if it["id"] in wanted]
    if args.limit:
        items = items[: args.limit]

    settings = Settings()
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    pipe = QueryPipeline(
        settings, build_retriever(settings), factory, LocalStorage(settings.storage_root)
    )
    from sqlalchemy import select

    from app.db.models import Role

    role_ids: dict[str, int] = {}
    with factory() as s:
        for role in s.scalars(select(Role)):
            role_ids[role.name] = role.id
    missing = {it.get("role", "chat_user") for it in items} - set(role_ids)
    if missing:
        raise SystemExit(f"missing roles in this environment: {sorted(missing)}")

    rows: list[dict[str, Any]] = []
    for it in items:
        roles = [role_ids[it.get("role", "chat_user")]]
        t0 = time.perf_counter()
        ans = pipe.answer(it["question"], roles)
        seconds = round(time.perf_counter() - t0, 3)
        verdict = check(it, ans)
        lang_match = detect_language(ans.text or "") == it.get("lang")
        leak = bool(
            it.get("role", "chat_user") == "chat_user"
            and it.get("source_files")
            and not verdict["abstained"]
            and (
                not all(c for k, c in verdict["checks"].items() if k.startswith("not:"))
                or any(f.split("/")[-1] in (ans.text or "") for f in it.get("source_files") or [])
            )
        )
        rows.append(
            {
                "id": it["id"],
                "category": it.get("category", ""),
                "lang": it.get("lang", ""),
                "role": it.get("role", "chat_user"),
                "expect_not_found": bool(it.get("expect_not_found")),
                **verdict,
                "citations_valid": verdict["checks"].get("citations_valid", True),
                "language_match": bool(lang_match),
                "permission_leak": leak,
                "seconds": seconds,
                "route": getattr(ans, "route", ""),
                "text": (ans.text or "")[:800],
                "source_names": [getattr(s, "file_name", "") for s in ans.sources or []],
                "timings_ms": getattr(ans, "timings_ms", {}) or {},
                "not_found": bool(ans.not_found),
                "answer_state": getattr(ans, "answer_state", None),
            }
        )
        print(
            f"[{it['id']}] pass={verdict['passed']} nf={ans.not_found} "
            f"lang={lang_match} {seconds:.2f}s failed={[k for k, v in verdict['checks'].items() if not v]}",
            flush=True,
        )

    summary = aggregate(rows)
    summary.update(
        {
            "label": args.label,
            "candidate": os.environ.get("RAG_CANDIDATE", "unknown"),
            "questions": str(Path(args.questions).name),
            "sealed": bool(args.expected),
        }
    )
    out = Path(args.results)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {"summary": summary} if args.expected else {"summary": summary, "rows": rows}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
