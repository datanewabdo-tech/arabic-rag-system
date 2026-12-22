#!/usr/bin/env bash
# Compare the two most recent eval results with each other and with the baseline.
set -uo pipefail
cd /mnt/d/rag-fix-arabic/backend
PY=/mnt/d/arabic-rag-system/backend/.venv/bin/python
files=$(ls -t /mnt/d/rag-fix-arabic/eval/results_*.json | head -3)
b2=$(echo "$files" | sed -n 1p)
b1=$(echo "$files" | sed -n 2p)
base=$(echo "$files" | sed -n 3p)
echo "#### B1 run vs B2 run ($b1 -> $b2)"
$PY /mnt/d/rag-fix-arabic/eval/compare_results.py "$b1" "$b2" || true
echo
echo "#### baseline vs B2 run ($base -> $b2)"
$PY /mnt/d/rag-fix-arabic/eval/compare_results.py "$base" "$b2" || true
