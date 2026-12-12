#!/usr/bin/env bash
# Compact view of an eval log: table rows and summary lines only.
set -uo pipefail
tr -d '\r' < "${1:-/mnt/d/rag-fix-arabic/eval/baseline.log}" \
  | grep -E '^(case|-{5,}|[a-zA-Z_0-9]+ +(PASS|FAIL|SKIP)|\{"summary)' \
  | cut -c1-175
