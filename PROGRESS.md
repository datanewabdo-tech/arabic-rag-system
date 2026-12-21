# PROGRESS - master work order v5

Updated: 2026-12-21. Branch `phase32-evidence-first-intelligence`.
Running stack: `rag-backend:1.0.24-candidate` (deployed 2026-12-20, `sha256:949d6835...`).
Switches: `DEPLOY_AUTHORIZED=false`, `LIVE_REINGEST_AUTHORIZED=false`.

## Done

- **WS0**: environment re-measured; new verified backup at
  `D:\backups\ws0-v3-20261221-104211` (Postgres dump 9.8 MB readable, Qdrant
  snapshot 100.3 MB hash-matched, 47 DuckDB files readable / 213 tables,
  31 eval datasets, 5 sealed expected files, compose/.env/container configs).
  No migration/Qdrant/DuckDB layout change needed for 1.0.24 (already at
  migration head `5d2c9a7b41e0`).
  BEFORE runs on the running 1.0.24 image: SSB-25 **25/25**, Inventory-36
  **36/36**, production 100-question suite **79/100** (auto 62/62, manual
  20/38), Arabic-11 **10/11** (permission case fails). Document dev/val from the
  same source: 45/60 and 41/60. Backend suite baseline: 596 passed / 82 skipped.
- **WS1**: master question bank confirmed in `eval/ssb/question_bank/`, hashes
  recorded (JSONL `28dd9ebe...`, CSV `ad08171e...`, README `6f5ab421...`),
  files set read-only. Validation: 4,911 records; JSONL/CSV parity 0 errors;
  no missing fields; every record has source evidence; 2,195 underlying groups
  all paired AR/EN; 0 exact duplicates, 19 near-duplicate pairs; independent
  DuckDB recomputation **4,760 VERIFIED, 0 MISMATCH, 145 UNVERIFIABLE, 6
  NOT_INGESTED**; no snapshot drift on the measurable counts. Splits built
  (seed 20261221, 40/30/30): dev 1,954 records / 875 groups, validation 1,468 /
  657, sealed 1,489 / 663; sealed expected outside the tree at
  `D:\backups\sealed_ssb_qb\sealed_expected.json`. Value-level scorer written
  with 14 unit tests.
- **WS1B**: `transcript_raw.txt` is absent; regression set built from the 19
  listed cases plus independent variants: 81 records (43 EN / 38 AR), expected
  values computed from raw DuckDB (closest pair 108 km; 13 identity conflicts;
  402 distinct MMSI without a valid IMO; MSC LEA II 4,869 fixes, longest gap
  233.43 h).

## Next

1. WS1D items 1-2: derived DuckDB tables and bilingual template answers.
2. WS1C items 1-3: identity engine, coverage engine, evidence/provenance records.
3. WS1C item 4: semantic planner with deterministic fast path and strict JSON validation.
4. WS1C items 5-8: temporal/geospatial engine, answer verification, follow-ups, evaluation.
5. WS2 executors, WS3 entity isolation, WS16 candidate + sealed runs.

## Done (continued)

- **WS1C/WS1D foundation**: `app/ssb/core.py` (identity engine merging only on valid
  MMSI/IMO with check digit, coverage engine over the dataset catalogue, evidence
  records, validated versioned plans that reject authorization fields, deterministic
  executors, bilingual templates) and `app/ssb/planner.py` (deterministic fast path +
  strict-JSON LLM planner with cache and one repair). `SSB_PLANNER_MODE=fast` by
  default; only validated deterministic ops may pre-empt existing handlers.
- **Measured**: planner-first with LLM plans regressed SSB-25 25/25 -> 14/25, so it
  is gated; gated SSB-25 25/25 and Inventory-36 36/36. Plan accuracy on the 40-item
  dev gold set is 1.0 after iteration, but **0.50 on a frozen 20-item held-out set**
  (AR 0.556, EN 0.455) - the 95% gate is NOT met.
- **Missing handler fixed**: direct latest/first AIS fix answer from fixes
  (previously the document lane answered a wrong date). Question-bank smoke 3/3.
- **Verifier**: claim verdict classes; 40 labeled claims: deterministic 42.5% vs
  Qwen judge 82.5% (AR 75%, EN 90%, p95 0.83 s). Enforce stays observe.
- **Proximity**: grid wraps at the antimeridian; boundary/duplicate/invalid tests.
- **SQL row guard**: unrelated vessel rows rejected before answering.
- **Security**: 40 injections, 0 injected markers after the forged-evidence fix,
  32/40 legitimate facts retained, 40/40 valid citations; authorization matrix
  7 principals / 0 unauthorized; 100-request concurrency 0 errors, p95 18.9 s.
- **Question bank**: 4,911 records validated (4,760 VERIFIED, 0 MISMATCH,
  145 UNVERIFIABLE, 6 NOT_INGESTED), splits built, 200-item dev sample run.


## Blockers

- No authenticated HTTP smoke is possible: no development passwords exist and
  existing users cover only super_admin, chat_user and ssb. Not worked around.
- `transcript_raw.txt` missing (used the listed case set).

## Metric trend

| Evaluation | 1.0.24 BEFORE | Latest candidate 1.0.27 |
|---|---|---|
| SSB-25 | 25/25 | 25/25 |
| Inventory-36 | 36/36 | 36/36 |
| production 100 | 79/100 | not rerun |
| Arabic-11 | 10/11 | not rerun |
| Document dev / val | 45/60 / 41/60 | not rerun |
| Document sealed | 30/60 (previous set) | **28/60**, citation 0.926, language 0.917 |
| Structured sealed | - | **60/60** |
| Question bank dev sample | **118/200 (59%)**, 14 contamination | not rerun |
| Plan accuracy | dev 1.0 / held-out 0.50 | unchanged |
| Verifier (120) | 120/120 | 120/120 |
| Security injections | 0/40 injected | 0/40 injected |
| Concurrency 100 | p95 18.9 s, 0 errors | not rerun |
