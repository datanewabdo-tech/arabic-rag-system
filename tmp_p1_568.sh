#!/usr/bin/env bash
# Phase 1 items 5, 6, 8: pinned versions, secret scan, TLS.
set -uo pipefail
C=/tmp/fresh-clone
cd "$C"
echo "===== 5: image tags ====="
grep -nE '^\s+image:|FROM ' docker-compose.prod.yml docker-compose.yml backend/Dockerfile frontend/Dockerfile 2>/dev/null | sed 's/^\.\///'
echo "-- VLLM_IMAGE in configs/production.env and .env.example --"
grep -n 'VLLM_IMAGE\|LLAMA' configs/production.env .env.example | head
echo "-- lock files --"
ls -la backend/uv.lock backend/pyproject.toml frontend/package-lock.json frontend/package.json 2>/dev/null | awk '{print $5, $9}'
echo "-- floating tags (latest / no tag) --"
grep -rnE 'image: [^ ]+$' docker-compose.prod.yml | grep -v ':' || echo "(all tagged)"
echo
echo "===== 6: .env ignored? ====="
grep -n '^\.env\|env' .gitignore | head -8
echo "-- .env tracked anywhere in history? --"
git log --all --oneline -- .env | head -3 || true
echo "-- secret-looking patterns in the working tree (file:line, pattern only) --"
grep -rInE '(JWT_SECRET|SECRET_KEY|PASSWORD|API_KEY|BEGIN [A-Z ]*PRIVATE KEY)[^=:]*[=:]' \
  --include=*.py --include=*.sh --include=*.yml --include=*.env --include=*.example \
  --include=*.md --include=*.json --include=*.toml . 2>/dev/null \
  | grep -v node_modules | grep -vi 'os.environ\|getenv\|Field(\|: str\|example\|placeholder\|<.*>\|\$\{' \
  | awk -F: '{print $1":"$2"  "$3}' | cut -c1-120 | head -20
echo "-- setup_server.sh secret generation --"
grep -n 'random\|secrets\|openssl\|JWT\|PASSWORD\|API_KEY' scripts/setup_server.sh | head -15
echo
echo "===== 8: TLS ====="
grep -rn 'cert.pem\|key.pem\|ssl_certificate\|tls' docker-compose.prod.yml frontend/nginx*.conf* 2>/dev/null | head -10
grep -n 'tls\|cert' .gitignore | head -5
grep -n 'tls\|cert\|openssl' scripts/setup_server.sh | head -12
ls -la data/tls 2>/dev/null || echo "data/tls not in clone (gitignored/absent)"
