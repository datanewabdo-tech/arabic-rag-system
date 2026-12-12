"""Scan eval answers for foreign scripts (Cyrillic, CJK, Greek, Hebrew, other).

usage: python3 tmp_scripts.py <results.json>
"""
import json
import re
import sys

RANGES = [
    ("cyrillic", r"[\u0400-\u04ff]"),
    ("cjk", r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]"),
    ("greek", r"[\u0370-\u03ff]"),
    ("hebrew", r"[\u0590-\u05ff]"),
    ("arabic", r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]"),
    ("latin", r"[A-Za-z\u00c0-\u024f]"),
]

doc = json.load(open(sys.argv[1], encoding="utf-8"))
for c in doc["cases"]:
    text = c.get("final") or ""
    if not text:
        continue
    counts = {name: len(re.findall(pat, text)) for name, pat in RANGES}
    letters = sum(counts.values())
    foreign = {k: v for k, v in counts.items() if k not in ("arabic", "latin") and v}
    other = [
        ch
        for ch in text
        if ch.isalpha() and not any(re.match(f"^{pat}$", ch) for _, pat in RANGES)
    ]
    if foreign or other:
        print(
            f"{c['id']:26} {c['status']:5} "
            f"ar={counts['arabic']:4} latin={counts['latin']:3} total={letters:4} "
            f"foreign={foreign} other={sorted(set(other))[:12]}"
        )
