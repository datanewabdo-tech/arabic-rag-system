#!/usr/bin/env bash
# Clean env comparison: key=value only (comments stripped), ignore docker-injected vars.
set -uo pipefail
clean() { grep -Ev '^(#|$)' | sed 's/[[:space:]]*#.*$//' | sed 's/[[:space:]]*$//' | sort; }
docker inspect rag-prod-api-1 --format '{{range .Config.Env}}{{println .}}{{end}}' | clean > /tmp/live_kv.txt
clean < /mnt/d/backups/env.bak.20261210-1558 > /tmp/bak_kv.txt
# drop image/base-image injected vars not present in .env backups
grep -Ev '^(COMPOSE_PROFILES_SEEN|DO_NOT_TRACK|GPG_KEY|HF_HUB|LANG|LC_|PYTHON|PATH|HOME|HOSTNAME|PWD|SHLVL|_|VIRTUAL_ENV|DEBIAN|NVIDIA|CUDA|TORCH|HF_|PIP_|UV_)' /tmp/live_kv.txt | sort > /tmp/live_kv2.txt
echo "== real differences (backup vs live) =="
diff /tmp/bak_kv.txt /tmp/live_kv2.txt && echo "(identical)"
