#!/usr/bin/env bash
# Phase 1: vLLM command, setup_server/create-user flags, docs headers.
set -uo pipefail
echo "===== vLLM command in the fresh clone ====="
grep -n -A6 'vllm:' /tmp/fresh-clone/docker-compose.prod.yml | grep -E 'command|--|model' | head -12
echo "disable-log-requests present: $(grep -c 'disable-log-requests' /tmp/fresh-clone/docker-compose.prod.yml)"
echo
echo "===== vLLM command in the LIVE compose (working tree) ====="
grep -n -A6 'vllm:' /mnt/d/arabic-rag-system/docker-compose.prod.yml | grep -E 'command|--|model' | head -12
echo "disable-log-requests present: $(grep -c 'disable-log-requests' /mnt/d/arabic-rag-system/docker-compose.prod.yml)"
echo
echo "===== working tree compose diff vs main HEAD ====="
cd /mnt/d/arabic-rag-system && git diff --stat docker-compose.prod.yml configs/production.env .env.example
git diff docker-compose.prod.yml | grep -E '^[-+].*(vllm|command|model|image|disable)' | head -20
echo
echo "===== setup_server.sh args ====="
grep -n -- '--profile\|--server-name\|PROFILE=\|SERVER_NAME=' /tmp/fresh-clone/scripts/setup_server.sh | head -10
echo
echo "===== create-user argparse ====="
grep -n 'create-user\|add_parser\|--roles\|RAG_NEW_USER_PASSWORD' /tmp/fresh-clone/backend/app/cli.py | head -12
