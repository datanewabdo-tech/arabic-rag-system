#!/usr/bin/env bash
# Phase 1 items 6 (redo), 7: secret scan and model delivery.
set -uo pipefail
C=/tmp/fresh-clone
cd "$C"
echo "===== 6: secret-looking assignments in the clone (pattern only) ====="
grep -rInE '(JWT_SECRET|SECRET_KEY|PASSWORD|API_KEY|PRIVATE KEY)[A-Z_]*[=:]' \
  --include=*.py --include=*.sh --include=*.yml --include=*.env --include=*.example \
  --include=*.md --include=*.json --include=*.toml --include=*.template . 2>/dev/null \
  | grep -v node_modules | grep -vE 'os\.environ|getenv|__GENERATE__|Field\(|: str|\$\{|<[^>]*>|_GENERATE' \
  | cut -c1-140 | head -25
echo
echo "===== 6b: real-looking values (long random strings) ====="
grep -rInE '=[A-Za-z0-9+/_-]{24,}' --include=*.py --include=*.sh --include=*.yml --include=*.example --include=*.template . 2>/dev/null \
  | grep -v node_modules | grep -vE 'sha256|hash|resolve|image|version|https?://' | cut -c1-100 | head -10
echo
echo "===== 7: models ====="
find . -name 'MANIFEST.json' -not -path './node_modules/*' | head
echo "-- download scripts --"
ls -la scripts/download_models.* 2>/dev/null
grep -n 'HF_HUB_OFFLINE\|TRANSFORMERS_OFFLINE\|offline' docker-compose.prod.yml backend/Dockerfile configs/production.env | head -8
echo "-- profiles --"
ls configs/ | head -20
grep -rn 'VLLM_GPU_MEMORY_UTILIZATION\|VLLM_MAX_MODEL_LEN\|RERANKER_DEVICE\|EMBEDDING_DEVICE' configs/*.env .env.example | head -12
echo "-- doctor deep --"
grep -n 'deep\|MANIFEST' backend/app/doctor.py | head -8
