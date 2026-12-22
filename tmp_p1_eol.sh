#!/usr/bin/env bash
# Phase 1 item 2: line endings of scripts/configs in a tree.
# usage: tmp_p1_eol.sh <dir>
set -uo pipefail
dir="$1"
cd "$dir"
echo "== $dir =="
echo -n ".gitattributes: "
if [ -f .gitattributes ]; then cat .gitattributes | tr '\n' ';'; else echo "MISSING"; fi
echo
printf '%-58s %6s %6s %s\n' file lines crlf shebang_cr
# every tracked-ish script/config file, plus any file with a shebang
files=$(find . -path ./.git -prune -o -path ./node_modules -prune -o -path ./data -prune -o -path ./models -prune -o -type f \( \
  -name '*.sh' -o -name 'Makefile' -o -name 'docker-compose*.yml' -o -name 'Dockerfile*' -o -name '.env.example' \
  -o -name '*.env' -o -name '*.py' -o -name '*.mjs' -o -name '*.md' \) -print | grep -v '/\.venv/' | sort)
crlf_files=0
for f in $files; do
  lines=$(wc -l < "$f")
  crlf=$(grep -c $'\r$' "$f" || true)
  sheb=$(head -1 "$f" | grep -c $'\r$' || true)
  if [ "$crlf" -gt 0 ]; then
    crlf_files=$((crlf_files + 1))
    printf '%-58s %6s %6s %s\n' "$f" "$lines" "$crlf" "$sheb"
  fi
done
echo "files with CRLF: $crlf_files / $(echo "$files" | wc -l)"
