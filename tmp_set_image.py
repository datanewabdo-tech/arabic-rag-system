"""Add RAG_BACKEND_IMAGE=rag-backend:1.0.3 to .env (backed up), verify key only."""
from pathlib import Path

p = Path("/mnt/d/arabic-rag-system/.env")
raw = p.read_bytes()
text = raw.decode("utf-8")
if "RAG_BACKEND_IMAGE=" in text:
    print("WARN: RAG_BACKEND_IMAGE already present - not touching")
else:
    nl = "\r\n" if b"\r\n" in raw else "\n"
    block = (
        nl
        + "# Backend image for api/worker (deploy 2026-12-12). Rollback: rag-backend:1.0.2"
        + nl
        + "RAG_BACKEND_IMAGE=rag-backend:1.0.3"
        + nl
    )
    with p.open("ab") as f:
        f.write(block.encode("utf-8"))
    print("appended RAG_BACKEND_IMAGE")

# Report only the non-secret image key, never other values.
for line in p.read_text(encoding="utf-8").splitlines():
    if line.startswith("RAG_BACKEND_IMAGE="):
        print("now:", line)
