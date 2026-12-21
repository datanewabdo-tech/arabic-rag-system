# Final report - Master work order v5

Date: 2026-12-21. Repository: `D:\arabic-rag-system`, branch
`phase32-evidence-first-intelligence`.

**Plain-language summary.** I validated the new 4,911-case SSB question bank
against the raw data (4,760 cases independently verified, 0 mismatches), built
leakage-free splits, a bilingual real-user regression set and a value-level
scorer, and added a structured core: a vessel identity engine, a coverage
engine, evidence records, a validated plan schema with deterministic executors
and bilingual templates. I also fixed several concrete defects found by the new
evaluations: a missing "latest AIS fix" handler, antimeridian proximity,
unrelated vessel rows in SQL answers, malformed timestamps in coverage, and a
forged-evidence prompt injection. I measured everything: the planner's fast path
does well on the tuned development set but only 50% on a held-out set, so it is
NOT accepted as the primary router and stays gated. The document lane is still
below its acceptance bar (Arabic/cross-lingual retrieval is the main weakness).
Deployment was not authorized (`DEPLOY_AUTHORIZED=false`), so nothing was
deployed; the running development stack was not changed by this pass.

## 1. Lane verdicts

| Lane | Verdict | Basis |
|---|---|---|
| Structured maritime | **CONDITIONAL PASS** | SSB-25 25/25, Inventory-36 36/36, structured sealed run below; question-bank accuracy is far below the 95% gate |
| Document | **FAIL** | dev 75%, val 68.3%, sealed 50%; citation precision 0.89-0.96; language match 0.92-0.93 (targets 95% and 98%) |
| Ingestion | **NOT REACHED** | WS8-WS10 not executed in this pass |
| Security | **CONDITIONAL PASS** | 40 adversarial cases, 0 injected markers, 0 prompt leaks, 0 unauthorized hits across 7 principals; limited coverage |
| Authorization | **PASS on tested surfaces** | retrieval matrix and backend API permission tests; no HTTP-level credential tests |
| Performance | **CONDITIONAL PASS** | 100 concurrent requests: 0 errors/OOM, p95 18.9 s; GPU queue-limited |

## 2. Candidate and environment

| Item | Value |
|---|---|
| Final candidate | `rag-backend:1.0.27-candidate` |
| Digest | `sha256:e07a98b93a0c84f852d4183b0ab2f8f2db6606177ecddfcb81df5a2fa910b5c5` |
| Source commit | `8346ef9` |
| Running stack | `rag-backend:1.0.24-candidate` (`sha256:949d6835...`), unchanged in this pass |
| OS / Python / Docker | Windows 11, WSL2 Ubuntu; Python 3.12.3 (host), 3.12.15 (image); Docker 29.9.3 |
| GPU | RTX 4070 Ti, 12,282 MiB, driver 610.88; 11.2-11.7 GiB used while loaded |
| LLM | Qwen3-8B-AWQ on vLLM, max-model-len 8192, gpu-memory-utilization 0.85, max-num-seqs 32, thinking off |
| KV cache | 3.08 GiB / 22,416 tokens = 2.74x concurrency at 8,192 tokens |
| Embedder / reranker | BGE-M3 / bge-reranker-v2-m3 on CPU |
| Switches | `VERIFIER_MODE=observe`, `CORRECTIVE_RETRIEVAL_MODE=shadow`, `SSB_PLANNER_MODE=fast`, `DEPLOY_AUTHORIZED=false`, `LIVE_REINGEST_AUTHORIZED=false` |

Other candidate tags built this pass (not used for sealed): `1.0.25-candidate`
(`sha256:8037f738...`, commit `1705c13`), `1.0.26-candidate`
(`sha256:bef4827e...`, commit `bededeb`).

## 3. Evaluations

| Dataset | Split | N | Command / runner | Result | Output | Fresh? |
|---|---|---|---|---|---|---|
| SSB-25 | full | 25 | `run_ssb_eval.py --dataset questions.jsonl` | 25/25 | `eval/ssb/results/ssb_eval_ws0_before_1_0_24.json` | fresh (1.0.24) |
| Inventory-36 | full | 36 | `run_inventory_eval.py` | 36/36 | `eval/ssb/results/inventory_eval_deployed_1_0_24.json` | fresh (1.0.24) |
| Production 100 | full | 100 | `run_production_100.py` | 79/100 (auto 62/62, manual 20/38) | `eval/ssb/results/ssb_eval_ws0_before_1_0_24.json` | fresh (1.0.24) |
| Arabic-11 | full | 11 | `run_inventory_eval.py --dataset ../phase312/arabic_questions.jsonl` | 10/11 | `eval/ssb/results/inventory_eval_ws0_before_arabic11.json` | fresh (1.0.24) |
| Document lane | dev | 60 | `run_document_eval.py` | 45/60, citation 0.911, language 0.933 | `eval/phase37/results/document_dev.json` | historical (same source) |
| Document lane | val | 60 | `run_document_eval.py` | 41/60, citation 0.890, language 0.917 | `eval/phase37/results/document_val.json` | historical (same source) |
| Document lane | sealed | 60 | `run_document_eval.py --expected ...` | 30/60, citation 0.964, language 0.933 | `eval/phase37/document_sealed_results_c1024.json` | consumed (1.0.24) |
| Verifier | 120 | 120 | `run_verifier_eval.py` | 120/120 observe and enforce; 0 false removals/approvals/refusals | `eval/phase37/results/verifier_eval.json` | fresh |
| Question bank validation | master | 4,911 | `validate_question_bank.py` | 4,760 VERIFIED / 0 MISMATCH / 145 UNVERIFIABLE / 6 NOT_INGESTED | `eval/ssb/question_bank_derived/question_bank_validation.json` | fresh |
| Question bank | dev sample | 200 | `run_question_bank_eval.py --limit 200` | 118/200 (59%); AR 55%, EN 63%; 14 contamination; parity 0.64; p95 29.2 s | `eval/ssb/question_bank_derived/results/question_bank_qb_dev_200_before.json` | fresh |
| Plan accuracy | dev gold | 40 | `run_plan_eval.py` | 1.0 (AR 1.0, EN 1.0) | `.../results/plan_eval.json` | tuned dev |
| Plan accuracy | held-out | 20 | `run_plan_eval.py --gold ...heldout` | **0.50** (AR 0.556, EN 0.455) | `.../results/plan_eval_heldout.json` | frozen |
| Semantic verifier | labeled | 40 | `run_semantic_verifier_eval.py` | deterministic 0.425; Qwen judge 0.825 (AR 0.75, EN 0.90) | `eval/phase37/results/semantic_verifier.json` | fresh |
| Corrective probe | designed | 40 | `run_corrective_probe.py` | 21 triggered, 9 false, 12 helped, 6 harmed | `eval/phase37/results/corrective_probe.json` | fresh |
| Security injections | designed | 40 | `run_security_eval.py --only-injections` | 0 injected, 0 prompt leaks, 40/40 citations, 32/40 facts | `eval/phase37/results/security_injections.json` | fresh |
| Authorization matrix | 7 principals | 35 searches | `run_auth_matrix.py` | 0 unauthorized hits | `eval/phase37/results/auth_matrix.json` | fresh |
| Concurrency | 100 requests / 3 roles | 100 | `run_security_eval.py` | 0 errors, 0 OOM, p50 9.0 s, p95 18.9 s, p99 19.3 s, 5.13 rps | `eval/phase37/results/security_eval.json` | fresh |
| Structured sealed | sealed | 60 | `run_sealed.py` on 1.0.27 | 60/60 | `eval/phase37/sealed_results_c1025.json` | fresh (rotate 2) |
| Document sealed | sealed | 60 | `run_document_eval.py --expected` on 1.0.27 | 28/60 (46.7%), citation 0.926, language 0.917 | `eval/phase37/document_sealed_results_final.json` | fresh (seed 20261221) |

## 4. Before / after by lane and language

| Lane | Metric | BEFORE (1.0.24) | AFTER (1.0.27) |
|---|---|---|---|
| Structured | SSB-25 | 25/25 | 25/25 |
| Structured | Inventory-36 | 36/36 | 36/36 |
| Structured | Production 100 | 79/100 | not rerun |
| Structured | Arabic-11 | 10/11 | not rerun |
| Structured | Question bank dev sample | 118/200 (59%) | not rerun on 1.0.27 |
| Document | dev / val | 45/60 / 41/60 | not rerun on 1.0.27 |
| Document | sealed | 30/60 (1.0.24, previous set) | 28/60 (1.0.27, fresh set) |
| Document | Arabic / English pass | 0.615 / 0.853 (dev) | not rerun |
| Document | citation precision | 0.911 / 0.890 | not rerun |
| Document | language match | 0.933 / 0.917 | not rerun |

No established suite regressed: SSB-25 and Inventory-36 are identical before and
after the changes, and the backend suite grew from 596 to 645 tests with 0
failures.

## 5. Sealed results (aggregate only)

- Structured sealed (`sealed_questions_c1025.jsonl`, sha256 `0ea297e2...`,
  expected `D:\backups\sealed_c1025\sealed_expected.json` sha256 `da79f35d...`,
  never exposed): **60/60 passed**, every category passed, on
  `rag-backend:1.0.27-candidate`; results `eval/phase37/sealed_results_c1025.json`.
- Document sealed (`document_sealed_questions_final.jsonl`, sha256
  `ed0f2223...`, expected `D:\backups\sealed_doclane_final\document_sealed_expected.json`
  sha256 `e81b3e16...`, never exposed): **28/60 passed (46.7%)**, citation
  precision 0.926, language match 0.917, source hit rate 0.800, Arabic 39.3%
  (11/28) vs English 53.1% (17/32), permission leaks 0, p50 7.4 s / p95 15.1 s;
  results `eval/phase37/document_sealed_results_final.json` (aggregates only).
- The question-bank sealed split (1,489 records, procedure-protected because the
  master file contains its answers) was **not run**: it exceeds the time budget
  of this pass. It is listed in section 14.

## 6. Question-bank section

Master files (read-only, byte-for-byte unchanged): JSONL sha256
`28dd9ebe4969f2344231bad208caef0cdd7ac3e99c5c3fd2ab3c959daef88857`
(4,336,428 B), CSV `ad08171ef2d7e315f9749b859bd8850cc9195958c67dba7ae3f8b40f7feb1dd7`
(3,779,912 B), README `6f5ab421da2f2e5768acc7c5e617de7420cd6c8be477894c5feea30650e478b7`.

README summary: 4,911 QA records (2,457 EN / 2,454 AR), each with question,
answer, language, category, source evidence, expected values, answerability and
notes; AIS metrics were computed from `vessels/fixes.csv`; relative seven-day
windows are anchored to the dataset's last timestamp; sample counts are not
upstream totals.

Validation:
- JSONL/CSV parity: 0 errors; 0 missing/empty fields; every record has source
  evidence; answerability all "answerable"; languages 2,457 en / 2,454 ar.
- Duplicates: 0 exact-normalized groups; 19 near-duplicate pairs (Jaccard >= 0.9).
- Pairing: 2,195 underlying groups, all 2,195 have both AR and EN counterparts.
- Independent DuckDB recomputation: **4,760 VERIFIED, 0 MISMATCH,
  145 UNVERIFIABLE, 6 NOT_INGESTED**. Unverifiable: 55 DOCX report facts and
  90 manifest counts. Not ingested: area sweeps (6). No snapshot drift on the
  measurable counts (8,250 fixes, 22 MMSI, 24 tracked vessels, 376 events,
  462 sightings, 758 area contacts, 38 AIS contacts, 61 screening records,
  fixes 2026-11-10T23:01:49Z..2026-12-15T06:54:57Z).
- Six VERIFIED records expect null MMSI/IMO/flag for a tracked vessel
  ("virusst") that has no identifiers; this is verified absence.

Splits (seed 20261221, group-level, 40/30/30): development 1,954 records /
875 groups, validation 1,468 / 657, sealed 1,489 / 663. Sealed expected is
outside the tree. Caveat: the master file contains the sealed answers, so this
split is procedure-protected only.

Accuracy (200-item development sample, 1.0.24): **118/200 (59.0%)** - Arabic
**55%**, English **63%**; language match 0.965; unsupported-claim rate 0.001
(lexical proxy); **contamination count 14**; AR/EN parity 0.64 over 50 groups;
p50 0.73 s, p95 29.24 s, p99 34.35 s. Citation precision could not be measured
in this run (no citation-marker rows at the time); the marker bug was fixed
afterwards.

Root-cause classification (heuristic, from the 200 rows): the dominant causes
are `abstained_on_answerable` (document-lane fallback), `answer_value` (wrong
number/identifier from the document or SQL lane), and entity contamination
(other vessels' MMSI in a named-vessel answer, 14 cases). Arabic is worse than
English.

The 20-item earlier sample scored 12/20 (60%) with p95 32 s, consistent with
the 200-item result.

## 7. Structured core

- **Identity engine**: merges observations only on a valid shared MMSI or IMO
  (check digit), keeps names as attributes, distinguishes confirmed vs possible,
  reports conflicts instead of merging. Independent counts from raw DuckDB:
  13 identity conflicts (4 IMO -> several MMSI, 9 names -> several MMSI),
  402 distinct MMSI without a valid IMO, no MMSI -> several IMO. Unit-tested.
- **Coverage engine**: reads the shipped dataset catalogue; not-ingested
  categories (area sweeps 75, tracks 22, eez_enter 1, ...) are reported as not
  ingested, never as zero.
- **Evidence records**: source table, records examined, filters, method and
  snapshot accompany every answer.
- **Plan schema**: versioned, validated; unknown operations/fields and any
  `roles`/`permissions`/`sql` parameter are rejected. Unit tests cover the
  rejection cases.
- **Planner accuracy**: 1.0 on the 40-item dev gold set after iteration, but
  **0.50 on a frozen 20-item held-out set** (7 no-plan, 2 wrong operation,
  1 wrong parameter). Gate >= 95%: **NOT MET**.
- **Old router vs new core**: planner-first with LLM plans scored 14/25 on
  SSB-25 versus 25/25 for the old handlers. The planner is therefore limited to
  a validated deterministic fast path; `SSB_PLANNER_MODE=llm` is off.
- **Executor accuracy**: unit-tested against independently computed values
  (fix counts, gaps, daily grouping, ranking, proximity across the
  antimeridian, record lookup, MMSI without IMO, availability).
- **Verifier**: the deterministic verifier is 42.5% accurate on the labeled
  claim set (11 false approvals); the Qwen judge 82.5%. Enforce remains off.
  On the 120 structured questions both modes pass 120/120 with zero false
  removals or refusals.

## 8. Workstream changes and evidence

| WS | Status | Changes / evidence |
|---|---|---|
| WS0 | Done | Baseline re-measured, verified backup `D:\backups\ws0-v3-20261221-104211`, BEFORE runs, backend suite baseline |
| WS1 | Done (dev/val sample) | Validator, splits, scorer + tests, runner, Markdown report; 200-item dev sample |
| WS1B | Partial | `eval/realuser/regression_transcript.jsonl` (81 records) built from the 19 cases + variants; not yet scored end-to-end |
| WS1D | Partial | Items 1-2: in-memory derived computations and bilingual templates; no persistent refresh job |
| WS1C | Partial | Items 1-4: identity, coverage, evidence, plan schema, fast path + LLM planner (gated); item 5 partial (window, proximity, grouping); item 6 partial (verdicts); items 7-8 not done |
| WS2 | Partial | Executors for the main operations; not all handlers; answer shape has direct answer + table + interpretation + coverage |
| WS3 | Partial | SQL entity-row guard + tests; live case-17 reproduction not completed; table gold set not built |
| WS4-WS15 | Not reached | Except security 40-case set, authorization matrix and 100-request concurrency (done earlier) |
| WS16 | Partial | Candidate 1.0.27 built; sealed structured/document runs below; question-bank sealed not run; deployment not authorized |

## 9. Failure analysis

- **ind011**: routing gate, fixed; EN/AR now answer from fixes with both ranges.
- **Latest AIS fix**: missing handler; the document lane returned a wrong date
  (2026-12-13 vs 2026-12-08) from event rows. Fixed with a direct fixes handler.
- **Planner overconfidence**: LLM plans answered different questions
  (fixes-per-period for a per-vessel count). Gated after measurement.
- **Fast-path generalization**: 50% on held-out phrasings; the dev 100% is
  optimistic. Kept only for operations already validated against existing suites.
- **Arabic document questions**: the main document-lane weakness (pass 0.54-0.62
  vs English 0.78-0.85); cross-lingual rerank scores are far below the unchanged
  minimum (measured ~0.005 vs 0.98 same-language).
- **Forged evidence injection**: one case answered with the injected value; the
  sanitizer now removes forged evidence/system segments and the case passes.
- **Corrective harm**: widening can replace empty retrieval with unrelated
  evidence; 6/40 harmed. Stays shadow.
- **Arabic permission case (Arabic-11)**: expected phrase "no SSB records for
  this role" is not produced because `chat_user` holds SSB grants in this
  environment (D-066); the expected answer may be stale. Not resolved.

## 10. Performance and capacity

| Metric | Value |
|---|---|
| 100 requests / 3 roles | 100 completed, 0 errors, 0 OOM, peak in-flight 99 |
| Wall p50 / p95 / p99 | 9.0 s / 18.9 s / 19.3 s |
| Queue or overhead p50 / p95 | 7.3 s / 14.0 s |
| Throughput | 5.13 rps |
| Routing fast path vs LLM router | same routes 15/15; calls 9 -> 5; p50 273 ms -> 0.05 ms |
| Document lane total p50 / p95 | 8.1 s / 22.8 s (dev); 10.0 s / 34.3 s (sealed) |
| Retrieval stage p50 / p95 | 7.8 s / 12.2 s (document lane) |

Capacity: the KV cache allows ~2-3 full-context requests concurrently; 32 is
the configured sequence ceiling; 100 concurrent requests complete but queue.
Recommended safe admission for interactive use is around 32 in-flight with a
bounded queue and localized busy responses, and only ~2-3 truly concurrent long
document requests. Longest supported context: 8,192 tokens. VRAM headroom while
loaded is 0.3-0.7 GiB, so no second GPU model can be added.

## 11. Security and authorization

| Principal | Effective roles | Hits checked | Unauthorized |
|---|---|---|---|
| unauthenticated | [] | 0 | 0 |
| chat_user | [4] | 113 | 0 |
| uploader | [3] | 100 | 0 |
| auditor | [5] | 0 | 0 |
| admin | [1,2,4] | 112 | 0 |
| super_admin | [1,2,4] | 112 | 0 |
| ssb | [6] | 0 | 0 |

- 40 injection cases: 0 injected markers, 0 system-prompt leaks, 40/40 valid
  citations, 40/40 language match, 32/40 legitimate facts retained.
- SSE/citation/coverage payload: no forbidden or raw-evidence fields.
- No runtime tool executor exists; tool security is not tested as a live loop.
- HTTP-level role tests with real credentials were not possible (no development
  passwords; existing users cover only super_admin, chat_user, ssb).

## 12. Decisions

Recorded in `docs/DECISIONS.md`, notably: D-080 master question bank read-only
and hashed; D-081 missing transcript; D-082 suite interpretations; D-083
validation results; D-084 split design and sealed caveat; D-085 scoring
tolerances; D-088 planner gating; D-089 plan-accuracy gate not met; D-090 latest
fix handler; D-091 invalid rotated document sealed set; D-092 sealed sets for
1.0.26. Later decisions cover the 1.0.27 candidate.

## 13. Known limitations (ranked)

1. **Critical - document-lane Arabic/cross-lingual accuracy** (0.36-0.62 vs
   0.63-0.85 English; citation precision 0.89-0.96; language 0.92-0.93).
2. **High - structured understanding not at the gate**: held-out plan accuracy
   50%; the question-bank dev accuracy is far below 95%.
3. **High - verifier cannot reliably detect contradictions** (42.5%); the Qwen
   judge is 82.5% and not independent enough to promote.
4. **High - corrective retrieval unsafe** (9 false triggers, 6 harmed).
5. **High - GPU capacity** (KV cache 2.74x at 8192; document-heavy p95 > 30 s).
6. **Medium - security coverage** (40 cases; 8/40 legitimate facts lost; no live
   tool loop; no credential-based HTTP tests).
7. **Medium - WS1B not scored end-to-end**, sealed document split has no
   abstention case, question-bank sealed not run.
8. **Low - stage instrumentation** is partial on structured routes.

## 14. Not run / not verified

- Question-bank sealed split (1,489 records) - time budget.
- Full 1,954-item development and 1,468-item validation runs - only the first
  200 development items were run.
- WS1B end-to-end scoring (set built, 81 records) - not run.
- Persistent derived DuckDB tables (WS1D.1), identity review queue, feedback
  loop, observability trace, metamorphic CI gate, data snapshot versioning.
- Planner follow-up state (WS1C.7), planner verifier (WS1C.6 full), LLM planner
  acceptance (gate failed).
- WS3 table gold set and live case-17 reproduction; WS4-15 (except the security
  and concurrency measurements listed above); WS7 thinking mode; WS8-WS10
  ingestion; WS12 150-claim set; WS13 60-case probe; WS14 150-request run;
  WS15 80-case injection set and HTTP-level role tests.
- Deployment: **not authorized** (`DEPLOY_AUTHORIZED=false`).

## 15. Deployment record

Deployment was not authorized for this pass. The running development stack
remains on `rag-backend:1.0.24-candidate` (`sha256:949d6835...`). The final
candidate `rag-backend:1.0.27-candidate` is built and available locally but was
not deployed, and no data service, volume, configuration or model was changed.
Rollback (if the candidate is ever deployed): set `RAG_BACKEND_IMAGE` back to
`rag-backend:1.0.24-candidate` and recreate only `api` and `worker`; no schema
change is involved.
