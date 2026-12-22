#!/usr/bin/env bash
# Prove the merged tree's app folder equals the running image, per file if it does not.
set -uo pipefail
cd /root/rag-sdv/backend
echo -n "merged  : "; find app -name '*.py' | sort | xargs sha256sum | sha256sum
echo "expected: 029376de2d2c3f5d42da6d76d86cde11d31db233ed0a03283991a783fc87914e  (rag-backend:1.0.4)"
echo
for f in app/retrieval/embeddings.py app/retrieval/rerank.py; do
  a=$(sha256sum "$f" | cut -d' ' -f1)
  b=$(docker run --rm --entrypoint sha256sum rag-backend:1.0.4 "/app/$f" | cut -d' ' -f1)
  if [ "$a" = "$b" ]; then echo "SAME  $f"; else echo "DIFF  $f  tree=$a image=$b"; fi
done
