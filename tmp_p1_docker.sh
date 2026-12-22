#!/usr/bin/env bash
# Phase 1 item 13: docker inventory (read-only).
set -uo pipefail
echo "-- exited/created containers"
docker ps -a --filter status=exited --filter status=created \
  --format '{{.Names}}  {{.Image}}  {{.Status}}  {{.CreatedAt}}' | head -20
echo "-- dangling images"
docker images -f dangling=true --format '{{.ID}}  {{.Size}}  {{.CreatedAt}}' | head -10
echo "-- vllm images"
docker images --format '{{.Repository}}:{{.Tag}}  {{.Size}}  {{.CreatedAt}}' | grep -i vllm || true
echo "-- rag images"
docker images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep '^rag-' || true
echo "-- system df"
docker system df
