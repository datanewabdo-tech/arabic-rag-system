"""Point RAG_BACKEND_IMAGE at a new tag (only that line is touched, nothing printed but it)."""
import sys
from pathlib import Path

tag = sys.argv[1]
p = Path("/mnt/d/arabic-rag-system/.env")
lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
out, done = [], False
for line in lines:
    if line.startswith("RAG_BACKEND_IMAGE="):
        out.append(f"RAG_BACKEND_IMAGE={tag}\n")
        done = True
    else:
        out.append(line)
if not done:
    out.append(f"RAG_BACKEND_IMAGE={tag}\n")
p.write_text("".join(out), encoding="utf-8")
for line in p.read_text(encoding="utf-8").splitlines():
    if line.startswith("RAG_BACKEND_IMAGE="):
        print("now:", line)
