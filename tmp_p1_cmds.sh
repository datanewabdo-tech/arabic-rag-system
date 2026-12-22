#!/usr/bin/env bash
# Phase 1 item 3: every command in docs/SERVER_DAY.md exists in the fresh clone.
set -uo pipefail
C=/tmp/fresh-clone
cd "$C"
echo "== files referenced by SERVER_DAY.md =="
for f in scripts/download_models.sh scripts/setup_server.sh scripts/firewall_ufw.sh docker-compose.prod.yml Makefile loadtest/my_questions.jsonl docs/INSTALL.md docs/TROUBLESHOOTING.md eval/reports/server_models.md GPU_REMEASURE.md; do
  if [ -e "$f" ]; then echo "OK      $f"; else echo "MISSING $f"; fi
done
echo
echo "== make targets present =="
for t in install models corpus images benchmark-one load-test doctor support-bundle; do
  if make -n "$t" >/dev/null 2>&1; then echo "OK      make $t"; else echo "PROBLEM make $t ($(make -n "$t" 2>&1 | head -1))"; fi
done
echo
echo "== flags accepted (from --help / source) =="
for s in scripts/download_models.sh scripts/setup_server.sh scripts/firewall_ufw.sh; do
  echo "-- $s --help"; timeout 60 bash "$s" --help 2>&1 | head -12 || true
done
echo
echo "== create-user flags in the CLI source =="
grep -n "create-user\|create_user\|--roles\|roles" backend/app/cli.py | head -15
echo
echo "== load-test target =="
grep -n "load-test\|LOADTEST" Makefile | head -10
