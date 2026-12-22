#!/usr/bin/env bash
# Phase 1 item 4a/4b/4c/4e: evidence for the known problems (fresh clone code).
set -uo pipefail
C=/tmp/fresh-clone
cd "$C"
echo "===== 4a: document visibility by ROLE, not permission ====="
grep -n "allowed_role_ids\|permission_filter" backend/app/retrieval/search.py | head -8
sed -n "$(grep -n 'def permission_filter' backend/app/retrieval/search.py | cut -d: -f1),+12p" backend/app/retrieval/search.py
echo "-- role ids of a user (api) --"
grep -n "role_ids\|user_roles" backend/app/api/deps.py | head -10
echo "-- default document roles --"
grep -rn "default_document_roles\|DEFAULT_DOCUMENT_ROLES" backend/app/core/settings.py backend/app/api/documents.py configs/production.env .env.example 2>/dev/null | head -10
echo
echo "===== 4b: LLM_DISABLE_THINKING ====="
grep -rn "disable_thinking\|LLM_DISABLE_THINKING\|no_think\|enable_thinking\|chat_template_kwargs" backend/app --include=*.py | head -20
echo
echo "===== 4c: doctor gpu check ====="
grep -n "proc/driver/nvidia\|nvidia/version\|torch.cuda\|def _gpu\|gpu" backend/app/doctor.py | head -20
echo
echo "===== 4e: WSL / drive-letter assumptions in tracked files ====="
grep -rn "/mnt/[cd]\|rag-fix-arabic\|9P\|drvfs" --include=*.sh --include=*.py --include=*.yml --include=Makefile --include=*.env --include=*.example --include=*.md . 2>/dev/null | grep -v node_modules | grep -v '/eval/reports/' | head -40
