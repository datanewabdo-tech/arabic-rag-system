#!/usr/bin/env bash
# Wait for rag-prod api and worker to report healthy (max 180 s).
set -uo pipefail
for i in $(seq 1 36); do
  api=$(docker inspect rag-prod-api-1 --format '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null)
  wk=$(docker inspect rag-prod-worker-1 --format '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null)
  echo "[$((i*5))s] api=$api worker=$wk"
  case "$api $wk" in
    *"healthy healthy"*) echo "BOTH HEALTHY"; exit 0 ;;
  esac
  case "$api" in *unhealthy*|*exited*) echo "API NOT HEALTHY"; exit 1 ;; esac
  case "$wk" in *unhealthy*|*exited*) echo "WORKER NOT HEALTHY"; exit 1 ;; esac
  sleep 5
done
echo "TIMEOUT waiting for health"; exit 1
