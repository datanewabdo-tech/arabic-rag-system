#!/usr/bin/env bash
# Read-only: list document versions in prod and run a psql file inside postgres.
# usage: tmp_psql.sh <local.sql>
set -uo pipefail
sqlf="$1"
docker cp "$sqlf" rag-prod-postgres-1:/tmp/q.sql
docker exec rag-prod-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /tmp/q.sql'
rc=$?
docker exec rag-prod-postgres-1 rm -f /tmp/q.sql
exit $rc
