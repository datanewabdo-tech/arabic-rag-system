#!/usr/bin/env bash
# Phase 1 item 13: inventory of temporary files (read-only).
set -uo pipefail
echo "===== WSL /tmp ====="
ls -la /tmp 2>/dev/null | head -40
echo
echo "===== /tmp/rag-fix-arabic (the brief's path) ====="
ls -d /tmp/rag-fix-arabic 2>/dev/null || echo "MISSING (worktree actually at /mnt/d/rag-fix-arabic)"
echo
echo "===== worktree status ====="
git -C /mnt/d/rag-fix-arabic status --short | head -30
echo "worktree commits in the main .git:"
cat /mnt/d/rag-fix-arabic/.git 2>/dev/null | head -1
echo
echo "===== project root scratch files ====="
cd /mnt/d/arabic-rag-system
ls -la tmp_* vllm-fix 2>/dev/null | head -30
find . -maxdepth 3 \( -name '*.bak*' -o -name '*.orig' -o -name '*.rej' \) -not -path './models/*' -not -path './data/*' -not -path './.git/*' 2>/dev/null | head -20
echo
echo "===== eval results older than latest ====="
ls -1 eval/results_*.json 2>/dev/null | head -3
echo "(branch worktree has $(ls -1 /mnt/d/rag-fix-arabic/eval/results_*.json 2>/dev/null | wc -l) eval result files)"
echo
echo "===== /mnt/d/ocr-output ====="
ls -la /mnt/d/ocr-output 2>/dev/null | head
echo
echo "===== /mnt/d/backups ====="
du -sh /mnt/d/backups 2>/dev/null
ls -la /mnt/d/backups 2>/dev/null | head -15
echo
echo "===== docker ====="
echo "-- exited/created containers"
docker ps -a --filter status=exited --filter status=created --format '{{.Names}}  {{.Image}}  {{.Status}}  {{.CreatedAt}}' | head -20
echo "-- dangling images"
docker images -f dangling=true --format '{{.ID}}  {{.Size}}  {{.CreatedAt}}' | head -10
echo "-- vllm images"
docker images --format '{{.Repository}}:{{.Tag}}  {{.Size}}  {{.CreatedAt}}' | grep -i vllm
echo "-- rag images"
docker images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep '^rag-'
echo "-- system df"
docker system df
