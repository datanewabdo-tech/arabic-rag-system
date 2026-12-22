#!/usr/bin/env bash
# Phase 1 item 1: running image vs branch tip; status categories.
set -uo pipefail
cd /mnt/d/arabic-rag-system
echo "== status categories (working tree) =="
git status --short | cut -c1-2 | sort | uniq -c
echo
echo "== untracked files =="
git ls-files --others --exclude-standard | head -40
echo "untracked total: $(git ls-files --others --exclude-standard | wc -l)"
echo
echo "== running api/worker image =="
docker inspect rag-prod-api-1 rag-prod-worker-1 --format '{{.Name}} {{.Config.Image}}'
echo
echo "== app folder hash: running image vs branch tip =="
echo -n "image  : "
docker run --rm --entrypoint bash rag-backend:1.0.4 -c 'cd /app && find app -name "*.py" | sort | xargs sha256sum | sha256sum'
echo -n "branch : "
cd /mnt/d/rag-fix-arabic/backend && find app -name '*.py' | sort | xargs sha256sum | sha256sum
echo
echo "== pipeline.py / enrich.py: image vs branch =="
docker run --rm --entrypoint sha256sum rag-backend:1.0.4 /app/app/generation/pipeline.py /app/app/ingestion/enrich.py
sha256sum /mnt/d/rag-fix-arabic/backend/app/generation/pipeline.py /mnt/d/rag-fix-arabic/backend/app/ingestion/enrich.py
