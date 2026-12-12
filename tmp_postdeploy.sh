#!/usr/bin/env bash
# Post-deploy status: image tags, api error count, image keys in .env (non-secret).
docker ps --filter name=rag-prod-api --filter name=rag-prod-worker \
  --format '{{.Names}}  {{.Image}}  {{.Status}}'
echo "== api ERROR log lines since deploy =="
docker logs rag-prod-api-1 2>&1 | grep -c '"level": "ERROR"' || true
echo "== api WARN sample =="
docker logs rag-prod-api-1 2>&1 | grep '"level": "WARNING"' | tail -3 || true
echo "== image keys =="
grep -E '^(RAG_BACKEND_IMAGE|RAG_VERSION)=' /mnt/d/arabic-rag-system/.env
