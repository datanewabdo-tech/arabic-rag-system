"""Truncate the corrupted D-041 append and re-apply it from a UTF-8 file."""
p = "/mnt/d/rag-fix-arabic/docs/DECISIONS.md"
src = "/mnt/d/arabic-rag-system/tmp_decisions_append.md"

lines = open(p, encoding="utf-8").read().splitlines(keepends=True)
cut = next(i for i, l in enumerate(lines) if l.startswith("## D-041"))
open(p, "w", encoding="utf-8").writelines(lines[:cut])
print("truncated at line", cut + 1)

with open(src, encoding="utf-8") as f:
    append = f.read()
with open(p, "a", encoding="utf-8") as f:
    f.write(append)

tail = open(p, encoding="utf-8").read().splitlines()
print("total lines:", len(tail))
for l in tail[-4:]:
    print(" ", l[:100])
