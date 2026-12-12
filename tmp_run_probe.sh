#!/usr/bin/env bash
# Run a probe script inside the deployed api container and keep only its JSON output lines.
# usage: tmp_run_probe.sh <script.py> [<jsonl-out>]
set -uo pipefail
script="$1"
out="${2:-}"
docker exec -i -w /app rag-prod-api-1 python - < "$script" 2>&1 \
  | python3 -c '
import json, sys
for line in sys.stdin:
    line = line.strip()
    if line.startswith("{") and "\"logger\"" not in line:
        try:
            obj = json.loads(line)
        except Exception:
            print(line); continue
        print(json.dumps(obj, ensure_ascii=False))
    ' | tee "${out:-/dev/null}"
