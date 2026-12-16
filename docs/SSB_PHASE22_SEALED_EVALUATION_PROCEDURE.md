# SSB Phase 2.2 - sealed evaluation procedure

The sealed SSB evaluation set stays protected. **It was not executed in Phase
2.2** and no sealed question or expected answer is reproduced in this document.

## 1. Protected artefact

| Item | Value |
|---|---|
| File | `eval/ssb/sealed.jsonl` |
| SHA-256 (recorded 2026-12-16) | `863F86E0098EC5DBFBC8664745858255EA7406C8F0DC605051C894BB21C5CC52` |
| Items | 3 (sealed 25 % subset; the public set is `eval/ssb/questions.jsonl`) |
| Last commit touching it | `25c74ef` (unchanged since) |
| Working-tree state | unmodified (`git status` empty for this file) |

The hash is of the sealed data only - it reveals nothing about its content.

## 2. Runner inspection (`eval/ssb/run_ssb_eval.py`)

* Reads the dataset with `Path.read_text()` - **read-only**; it has no code path
  that writes to the dataset or to expected values.
* Console output per item: `id`, route, `not_found`, seconds and the **names**
  of failed checks - no question text, no expected answer, no answer text.
* Writes one JSON with the full results (including question and answer text) to
  `eval/ssb/results/ssb_eval_<label>.json`, and prints a `SUMMARY` line with
  counts and per-category totals.
* Answers run through the real pipeline as the `chat_user` role; no
  conversation or message is persisted by this runner.

## 3. Exact safe procedure for a future authorised run

Preconditions: explicit authorization; code frozen (no changes afterwards);
existing-data regression already run.

```bash
# 0. verify the sealed file before the run
sha256sum eval/ssb/sealed.jsonl     # must be 863F86E0...CC52

# 1. run inside the api container, with the code overlay, in a restricted dir
docker cp backend/app/. rag-prod-api-1:/tmp/ssb_code2/app/
docker cp eval/ssb/run_ssb_eval.py eval/ssb/sealed.jsonl rag-prod-api-1:/tmp/ssb_code2/eval/ssb/
docker exec -w /tmp/ssb_code2/eval/ssb -e PYTHONPATH=/tmp/ssb_code2:/app rag-prod-api-1 \
  python run_ssb_eval.py --dataset sealed.jsonl --label sealed_<date>

# 2. keep only the aggregate: read the summary, do not print item results
docker exec rag-prod-api-1 python -c "import json; d=json.load(open('/tmp/ssb_code2/eval/ssb/results/ssb_eval_sealed_<date>.json')); print(d['summary']['passed'], '/', d['summary']['n'])"

# 3. store the full JSON outside version control, restricted, then remove it
docker cp rag-prod-api-1:/tmp/ssb_code2/eval/ssb/results/ssb_eval_sealed_<date>.json <restricted-dir>/
docker exec rag-prod-api-1 rm -f /tmp/ssb_code2/eval/ssb/results/ssb_eval_sealed_<date>.json

# 4. verify the sealed file after the run
sha256sum eval/ssb/sealed.jsonl     # must be unchanged
```

Safeguards:

1. Never mix sealed and public questions in one run (`--dataset` is explicit).
2. Never paste item-level output into a document, chat or commit; report only
   `passed / n` (and optionally the per-category aggregate).
3. The full JSON is kept outside the repository in an access-restricted folder,
   never committed.
4. Never change the sealed file, its expected values or the scorer.
5. Never use the result to change code, prompts or thresholds; if it exposes a
   defect, fix it from independent evidence and re-run only with authorization.
6. Do not run it repeatedly against different builds (each run consumes its
   independence).

## 4. Status

| Item | Status |
|---|---|
| Sealed dataset unchanged | verified (§1) |
| Hash preserved | verified (§1) |
| Runner does not print questions/expected answers | verified by inspection (§2) |
| Output can be restricted to an aggregate | procedure §3 step 2 |
| Result can be stored outside version control | procedure §3 step 3 |
| The run cannot modify the sealed data | verified by inspection (read-only) |
| Execution in Phase 2.2 | **not executed** (not authorized) |
