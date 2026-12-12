#!/bin/sh
echo "== PROMPT_VERSIONS =="
grep -n "PROMPT_VERSIONS" /app/app/generation/pipeline.py
echo "== rule 12 area in answer prompt =="
grep -rn "rule 12\|12\." /app/app/prompts/answer_ar.md 2>/dev/null | tail -5
echo "== tail of answer_ar =="
tail -12 /app/app/prompts/answer_ar.md 2>/dev/null
echo "== RETRY_REMINDER =="
grep -c "RETRY_REMINDER" /app/app/generation/pipeline.py
echo "== NOT_FOUND_MIN_CONTENT =="
grep -c "NOT_FOUND_MIN_CONTENT" /app/app/generation/pipeline.py
