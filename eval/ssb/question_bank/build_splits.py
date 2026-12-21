"""WS1.4: build leakage-free development / validation / sealed splits.

Paraphrases and Arabic/English counterparts of the same underlying question are
one group (group key = category + canonical expected values); a whole group is
assigned to one split. Sealed expected answers are written outside the working
tree; the in-tree sealed questions file contains no answers.

    python eval/ssb/question_bank/build_splits.py --seed 20261221
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
JSONL = HERE / "SSB_RAG_QA_Evaluation_Question_Bank.jsonl"
SPLITS = ("development", "validation", "sealed")


def group_key(record: dict[str, Any]) -> str:
    return json.dumps(
        [record.get("category"), record.get("expected_values")],
        sort_keys=True,
        ensure_ascii=False,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261221)
    ap.add_argument("--sealed-dir", default="D:/backups/sealed_ssb_qb")
    ap.add_argument("--out-dir", default=str(HERE.parent / "question_bank_derived" / "splits"))
    ap.add_argument(
        "--ratios",
        default="0.4,0.3,0.3",
        help="development,validation,sealed group shares",
    )
    args = ap.parse_args()
    records = [
        json.loads(line)
        for line in JSONL.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        groups[group_key(r)].append(r)
    keys = sorted(groups)
    # Stratify by the dominant category of the group (all members share it).
    by_cat: dict[str, list[str]] = defaultdict(list)
    for key in keys:
        by_cat[groups[key][0]["category"]].append(key)
    rng = random.Random(args.seed)
    ratio = [float(x) for x in args.ratios.split(",")]
    assert len(ratio) == 3 and abs(sum(ratio) - 1.0) < 1e-6
    assignment: dict[str, str] = {}
    for cat in sorted(by_cat):
        cat_keys = by_cat[cat]
        rng.shuffle(cat_keys)
        n = len(cat_keys)
        n_dev = round(n * ratio[0])
        n_val = round(n * ratio[1])
        for i, key in enumerate(cat_keys):
            assignment[key] = (
                "development" if i < n_dev else "validation" if i < n_dev + n_val else "sealed"
            )
    split_records: dict[str, list[dict[str, Any]]] = {s: [] for s in SPLITS}
    for key, members in groups.items():
        for r in members:
            split_records[assignment[key]].append(r)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sealed_dir = Path(args.sealed_dir)
    sealed_dir.mkdir(parents=True, exist_ok=True)
    for split in SPLITS:
        rows = split_records[split]
        if split == "sealed":
            public = [
                {k: v for k, v in r.items() if k not in ("answer", "expected_values")}
                for r in rows
            ]
            expected = {r["id"]: {"answer": r["answer"], "expected_values": r["expected_values"]} for r in rows}
            (out / "sealed_questions.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in public) + "\n",
                encoding="utf-8",
            )
            (sealed_dir / "sealed_expected.json").write_text(
                json.dumps(expected, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
        else:
            (out / f"{split}_questions.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8",
            )
        ids = sorted(r["id"] for r in rows)
        (out / f"{split}_ids.json").write_text(
            json.dumps({"seed": args.seed, "ratios": args.ratios, "ids": ids}, indent=1) + "\n",
            encoding="utf-8",
        )
        print(
            split,
            "records",
            len(rows),
            "groups",
            len({group_key(r) for r in rows}),
            "ar/en",
            Counter(r["language"] for r in rows),
        )
    print("groups total", len(groups), "records", len(records))
    print("sealed expected ->", sealed_dir / "sealed_expected.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
