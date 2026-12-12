#!/bin/sh
# Verify the built image contains the D-041 fix (e16d7a3 tree).
echo "== textutils module =="
python -c "import app.core.textutils as t; print('CONTAIN_SIMILARITY=', t.CONTAIN_SIMILARITY, 'DUP_SIMILARITY=', t.DUP_SIMILARITY)"
echo "== pipeline constants =="
grep -n "MAX_LIST_ITEMS = " /app/app/generation/pipeline.py
grep -c "_dedupe_and_cap" /app/app/generation/pipeline.py
echo "== enrich loop branch =="
grep -c "llm_loop_detected" /app/app/ingestion/enrich.py
grep -c "skip_cache" /app/app/ingestion/enrich.py
echo "== prompts =="
grep -n "PROMPT_VERSIONS" /app/app/generation/pipeline.py
