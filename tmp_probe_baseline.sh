#!/usr/bin/env bash
# Baseline container: DEPLOYED image code (no branch mount), prod env/network.
set -euo pipefail
exec docker run --rm -i \
  --network rag-prod_internal \
  --env-file <(docker inspect rag-prod-api-1 --format '{{range .Config.Env}}{{println .}}{{end}}') \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -v /mnt/d/arabic-rag-system/models:/models:ro \
  -v /mnt/d/arabic-rag-system/data/storage:/data/storage:ro \
  --workdir /app \
  rag-backend:1.0.2 python -
