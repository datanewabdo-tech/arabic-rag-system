#!/usr/bin/env bash
# Phase 1 item 2 (continued): syntax-check every shell script in a tree.
# usage: tmp_p1_bashn.sh <dir>
set -uo pipefail
cd "$1"
echo "shellcheck: $(command -v shellcheck || echo 'NOT INSTALLED')"
bad=0
n=0
while IFS= read -r f; do
  n=$((n + 1))
  if ! bash -n "$f" 2>/tmp/bashn.err; then
    bad=$((bad + 1))
    echo "SYNTAX FAIL: $f"
    head -3 /tmp/bashn.err
  fi
  if command -v shellcheck >/dev/null 2>&1; then
    if ! shellcheck -S error "$f" >/tmp/sc.out 2>&1; then
      echo "SHELLCHECK ERROR: $f"
      head -5 /tmp/sc.out
    fi
  fi
done < <(find . -path ./.git -prune -o -path ./node_modules -prune -o -type f -name '*.sh' -print | sort)
echo "scripts checked: $n, syntax failures: $bad"
echo
echo "== shebang lines ending with CR =="
grep -rlI $'\r' --include='*.sh' . 2>/dev/null | head || true
