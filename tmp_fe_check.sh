#!/usr/bin/env bash
# Frontend checks with the Windows node available in WSL (dev machine only).
set -uo pipefail
cd /mnt/d/rag-fix-arabic/frontend
N='/mnt/c/Program Files/nodejs/node.exe'
"$N" node_modules/typescript/bin/tsc -b > /tmp/fe_tsc.log 2>&1
echo "TSC_EXIT=$?"
tail -5 /tmp/fe_tsc.log
"$N" node_modules/vitest/vitest.mjs run > /tmp/fe_test.log 2>&1
echo "TEST_EXIT=$?"
tail -15 /tmp/fe_test.log
