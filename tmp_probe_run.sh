#!/usr/bin/env bash
# Throwaway container: branch code mounted read-only + prod env, network and services.
set -euo pipefail
exec docker run --rm -i \
  --network rag-prod_internal \
  --env-file <(docker inspect rag-prod-api-1 --format '{{range .Config.Env}}{{println .}}{{end}}') \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e RUNS="${RUNS:-10}" \
  -v /mnt/d/rag-fix-arabic/backend/app:/app/app:ro \
  -v /mnt/d/arabic-rag-system/models:/models:ro \
  -v /mnt/d/arabic-rag-system/data/storage:/data/storage:ro \
  --workdir /app \
  rag-backend:1.0.2 python -
