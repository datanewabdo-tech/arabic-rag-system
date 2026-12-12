#!/usr/bin/env bash
# Compare live api-container env + compose file against the latest timestamped backups.
set -uo pipefail
docker inspect rag-prod-api-1 --format '{{range .Config.Env}}{{println .}}{{end}}' \
  | grep -Ev '^(PATH|PYTHON|LANG|HOME|HOSTNAME|PWD|SHLVL|_|LC_|VIRTUAL_ENV)=' \
  | sort > /tmp/live_env.txt
grep -Ev '^(#|$)' /mnt/d/backups/env.bak.20261210-1558 | sort > /tmp/bak_env.txt
echo "== env: live vs backup(1558) =="
diff /tmp/bak_env.txt /tmp/live_env.txt && echo "(identical)"
echo
echo "== production.env: workspace vs backup(1558) =="
diff /mnt/d/backups/production.env.bak.20261210-1558 /mnt/d/arabic-rag-system/configs/production.env && echo "(identical)"
echo
echo "== docker-compose.prod.yml: workspace vs backup(1558) =="
diff /mnt/d/backups/docker-compose.prod.yml.bak.20261210-1558 /mnt/d/arabic-rag-system/docker-compose.prod.yml && echo "(identical)"
echo
echo "== current image refs in workspace compose =="
grep -n 'image:' /mnt/d/arabic-rag-system/docker-compose.prod.yml
echo
echo "== RAG_BACKEND_IMAGE / RAG_VERSION in live env =="
grep -E '^(RAG_BACKEND_IMAGE|RAG_VERSION)=' /tmp/live_env.txt
