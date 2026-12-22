#!/usr/bin/env bash
# Phase 1 item 3 (cont.) and 4f: flags in source, project names, loadtest files.
set -uo pipefail
C=/tmp/fresh-clone
cd "$C"
echo "== download_models.sh flags =="
grep -n -- "--only\|--llm\|--profile\|usage" scripts/download_models.sh | head -15
echo
echo "== firewall_ufw.sh flags =="
grep -n -- "--users\|--admins\|--dry\|usage\|ufw " scripts/firewall_ufw.sh | head -25
echo
echo "== loadtest dir =="
ls -la loadtest 2>/dev/null || echo "no loadtest dir"
echo
echo "== eval/reports in clone =="
ls eval/reports 2>/dev/null | head -5 || echo "no eval/reports"
echo
echo "== project names: Makefile / scripts / compose =="
grep -n "rag-bench\|rag-prod\|-p " Makefile | head -20
grep -rn "rag-bench\|COMPOSE_PROJECT_NAME\|-p rag" scripts/*.sh configs/production.env .env.example 2>/dev/null | head -20
grep -n "^name:" docker-compose.prod.yml docker-compose.yml 2>/dev/null
