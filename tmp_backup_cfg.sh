#!/usr/bin/env bash
# Timestamped config backups; verify with hashes only (never print contents).
set -euo pipefail
cd /mnt/d/arabic-rag-system
TS="$(date +%Y%m%d-%H%M)"
for f in .env configs/production.env docker-compose.prod.yml; do
  dst="/mnt/d/backups/$(basename "$f").bak.$TS"
  cp -p "$f" "$dst"
  a=$(sha256sum "$f" | cut -d' ' -f1)
  b=$(sha256sum "$dst" | cut -d' ' -f1)
  [ "$a" = "$b" ] && echo "OK  $(basename "$f") -> $(basename "$dst")  sha256=${a:0:12}..." || { echo "MISMATCH $f"; exit 1; }
done
ls -la /mnt/d/backups | grep "$TS"
