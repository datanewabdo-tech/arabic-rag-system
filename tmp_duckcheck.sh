#!/usr/bin/env bash
# Read-only: where is the DuckDB table store inside api and worker?
for c in rag-prod-api-1 rag-prod-worker-1; do
  echo "== $c"
  docker exec "$c" sh -c 'ls -la /data 2>/dev/null; find /data -maxdepth 3 -name "*.duckdb*" 2>/dev/null' || true
done
