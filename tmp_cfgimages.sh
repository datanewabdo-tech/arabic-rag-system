#!/usr/bin/env bash
# Print resolved image per service (no env values).
cd /mnt/d/arabic-rag-system
docker compose -p rag-prod -f docker-compose.prod.yml config 2>/dev/null \
 | awk '
   /^  [a-z][a-zA-Z0-9_-]*:$/ { svc=$1; sub(":$","",svc) }
   /^    image: / { if (svc != "") print svc, $2 }
 ' | sort -u
