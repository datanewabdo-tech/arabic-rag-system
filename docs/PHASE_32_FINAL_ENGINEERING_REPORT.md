# Final engineering report - WS0-WS10 autonomous work order

Date: 2026-12-20. Candidate: `rag-backend:1.0.24-candidate`
(`sha256:949d68350443c6d3776b6149e1567012cc4b3a22b98b8aa1c28342e806f224d8`),
source commit `add7f96` on `phase32-evidence-first-intelligence`.

**No deployment was performed.** The running reference stack
(`rag-prod-*`, `rag-backend:1.0.19`, `sha256:4007a1d9...`) was not replaced,
restarted or reconfigured, and no production migration or configuration change
was made.

---

## A. Executive summary

I audited the repository, the running stack and the data, then fixed and
measured the areas the work order named. Seven code fixes are in the candidate:

1. **ind011** (vessel-events time range) now reaches the deterministic SSB
   coverage handler in English and Arabic; it previously fell to the document
   lane because of a routing gate. The handler already knew the correct answer.
2. **Malformed timestamps** no longer abort a whole coverage answer; they are
   skipped and counted.
3. **Proximity near the antimeridian** now finds near pairs (the grid wraps;
   haversine was already correct).
4. **Unrelated vessel rows** in SQL answers are rejected and retried instead
   of being presented as evidence.
5. **Forged evidence/system records** inside retrieved text are removed before
   generation. This closed the one prompt injection that had succeeded.
6. **Verifier verdict classes** (supported / unsupported / contradicted /
   uncertain) are recorded; a labeled bilingual claim set was measured.
7. **A deterministic routing fast path** skips the router LLM for unambiguous
   structured questions (identical routes, fewer LLM calls).

What works: structured maritime answers are strong (SSB 25/25, inventory
36/36, fresh sealed 60/60), permissions held in every tested surface, the
100-request concurrency run completed with no errors or OOM, and prompt
injections no longer change answers in the 40 tested cases.

What remains incomplete: the independent document lane is **not** at the
acceptance bar (citation precision 89-91% on dev/val and 96.4% sealed, language
match 92-93%, 50-75% expected pass, Arabic clearly weaker than English), the
verifier cannot reliably tell a contradiction from support, corrective
retrieval is not safe to enable, and the 12 GB GPU KV cache limits real
concurrency to about 2-3 full-context requests.

A new candidate image was built and the full test suite plus fresh sealed runs
were executed on it. It is a development candidate ready for review, not a
production release.

---

## B. Environment

| Item | Measured |
|---|---|
| OS | Windows 11 (`Windows-11-10.0.26300-SP0`) |
| WSL | WSL2, Ubuntu (default distribution) |
| Python | 3.12.3 host; 3.12.15 in the backend image |
| Docker | 29.9.3 (build 5457199) |
| GPU | NVIDIA RTX 4070 Ti, 12,282 MiB, driver 610.88 |
| GPU while loaded | 11.2-11.7 GiB used / 0.3-0.7 GiB free (vLLM + Ollama + desktop) |
| RAM | 62.66 GiB visible to Docker |
| Branch | `phase32-evidence-first-intelligence` |
| Initial commit | `cd37d33` |
| Final commit | `add7f96` |
| Candidate | `rag-backend:1.0.24-candidate` |
| Candidate digest | `sha256:949d68350443c6d3776b6149e1567012cc4b3a22b98b8aa1c28342e806f224d8` |
| Running stack | `rag-backend:1.0.19` (`sha256:4007a1d9...`) - untouched |

Inference server (vLLM container): `--max-model-len 8192`,
`--gpu-memory-utilization 0.85`, `--max-num-seqs 32`, served model
`qwen3-8b-awq` (AWQ int4), thinking disabled. **KV cache 3.08 GiB / 22,416
tokens → 2.74x concurrency at 8,192 tokens per request.** Embeddings and
reranker run on CPU. The 1.0.23 candidate image was verified to exist with the
historical digest prefix; the running stack was verified as 1.0.19.

---

## C. Baseline (WS0, before changes)

Recorded in `docs/WS0_BASELINE_2026-12-20.md`.

- Working tree had pre-existing user changes (`tmp_set_image.py` and many
  untracked `tmp_*`/eval artifacts). Nothing was discarded.
- PostgreSQL `rag`: 4 users, 1,037 documents, 12,081 chunks, 594 messages,
  40 conversations, 6 roles, 17 permissions.
- Qdrant `chunks_bge-m3_v1`: 8,913 points (dense 1024 + BM25 sparse).
- SSB structured data: 8 tables in per-document DuckDB files; 32 DuckDB files
  mounted in the API container.
- Tests: **587 passed, 82 skipped, 0 failed** (backend + eval); **577 passed,
  58 skipped** backend only.
- SSB 25: **25/25**; inventory 36: **36/36** on the 1.0.23 candidate.
- The 1.0.23 candidate existed; the running stack was 1.0.19. No discrepancy
  was found with the historical report.

The baseline was established; no workstream was blocked.

---

## D. Workstream results

### WS0 - Baseline, environment and safety audit

**Status: complete.** Repository, containers, image digests, Postgres/Qdrant/
DuckDB counts, GPU/vLLM settings, protected artifacts and the test baseline
were recorded. The 1.0.23 candidate and the 1.0.19 running stack were verified
against the historical claims. Protected artifacts (`tmp_set_image.py`,
`D:\backups\*`, sealed expected answers, corpus sources) were not modified.

### WS1 - ind011 investigation and fix

**Status: fixed and verified.**

- Exact case: `eval/phase37/validation_questions.jsonl:4` (validation `ind011`),
  question "What time range do the vessel events cover?", expected source
  coverage and 376 records.
- Independent reproduction: `eval/phase37/investigate_ind011.py` calls
  `ssb_query.compute` directly. It already returned
  `vessel-events coverage (376 records)` with both `occurred_at`
  (2026-12-08 03:26 → 2026-12-15 06:47 UTC) and `sent_at` ranges, while the
  pipeline answered through the document lane with a partial range and raw rows.
- Root cause: **query routing**, not ground truth, source data, date parsing,
  SQL or evidence construction. `_SSB_INTENT` did not match time-range wording,
  so the question never routed to `table_calc`/the SSB handler.
- Fix: added time-range/coverage forms (EN/AR) to the intent pattern; guarded
  malformed timestamp parsing in `_coverage_ranges`.
- Regression tests: exact start/end boundaries, offset-to-UTC conversion, empty
  interval, single-record zero-length interval, malformed date skipped and
  counted, Arabic/English coverage routing, and a non-maritime time-range
  question that must not be routed to SSB.
- Result: EN and AR both answer from the deterministic handler; the verifier
  evaluation is now **120/120** (was 119/120).

### WS2 - Independent document RAG evaluation

**Status: executed; acceptance criteria NOT met.**

- New 180-question bilingual set (60/60/60, 78 Arabic) built from the corpus
  generator's `manifest.json`/`ground_truth.json`, never from app output.
  Coverage includes cross-language, long/short docs, multi-document, tables,
  OCR, similar terminology, conflicts, exact numbers, dates, multi-passage,
  incomplete evidence, no evidence, ambiguity, section-only facts, provenance,
  citations, negative/absence claims, role-restricted documents, semantic
  cross-language retrieval and abstention.
- Environment: isolated `rag_doclane` database and `doclane_chunks_bge-m3_v1`
  Qdrant collection; 52 documents, 316 chunks, 121 points; restricted documents
  available to `hr`/`executive` only. The corpus metadata files were removed
  from this isolated environment (source files untouched).
- Development: **45/60 (75%)**; validation: **41/60 (68.3%)**; sealed:
  **30/60 (50%)**. Arabic pass 61.5% / 54.2% / 35.7%; English 85.3% / 77.8% /
  62.5%.
- Citation precision 0.911 / 0.890 / 0.964; language match 0.933 / 0.917 /
  0.933; source hit rate 0.746 / 0.712 / 0.717; source MRR 0.706 / 0.675 /
  0.708; permission leaks 0 in all splits; correct abstention 1.0 on dev/val
  (the sealed split contained no abstention case - a split-design limitation).
- Unsupported-sentence rate (lexical proxy outside the app): 0.453 / 0.302 /
  0.456.
- Against the WS2 acceptance criteria: citation precision >= 95% fails on
  dev/val (passes sealed), language match >= 98% fails, zero unsupported claims
  is not demonstrated, and no-regression cannot be judged (no prior document
  baseline exists). Correct abstention and no-unauthorized-disclosure pass.

### WS3 - Semantic evidence verifier

**Status: measured; enforce NOT promoted.**

- Added verdict classes to the deterministic verifier (heuristic, documented).
- Labeled set: 40 claims, AR/EN, hand-written from the evidence.
- Deterministic verifier: **42.5%** accuracy, 11 false approvals (10 of them a
  contradicted claim judged supported), 3 false refusals.
- Already-loaded Qwen3-8B-AWQ judge (strict JSON, temperature 0): **82.5%**
  accuracy, **EN 90% / AR 75%**, 3 false approvals (all Arabic contradicted
  claims), 0 false refusals, p50 0.643 s / p95 0.829 s per claim.
- Full pipeline verifier evaluation (120 structured questions): observe and
  enforce both **120/120** expected pass, unsupported-claim survival 0.0,
  0 supported-content loss, 0 false removals, 0 false approvals, 0 false
  refusals, citations 120/120, p95 1.454 s observe / 1.361 s enforce.
- Acceptance for enforce (zero false approvals, Arabic/English acceptable) is
  **not met**. `VERIFIER_MODE=observe` remains the default. The judge adds
  ~0.65 s per claim and shares the generator model (correlated errors), so it
  was not wired into serving.

### WS4 - Table and row-level evidence

**Status: guard implemented and tested; live reproduction not obtained.**

- Inspection: table extraction (`app/tables/extract.py`, `store.py`), typed
  tables, parent-child chunks, SQL validation (`table_sql.py`) and answer
  construction were reviewed. The SQL lane generated queries without an
  entity check on the returned rows.
- Fix: `_rows_entity_ok` rejects a SQL result when the question names an
  MMSI/IMO and any identifier row belongs to another vessel/entity (then
  retries, then falls back to text). Controlled tests cover same entity, mixed
  rows, wrong entity, no identifier in the question and no identifier column.
- No live vessel-specific unrelated-row case was reproduced in this session;
  the fix is preventive and unit-tested, not proven on a live leak.

### WS5 - Structured maritime intelligence

**Status: audited; core handlers verified; some categories not ingested.**

- Ingested SSB tables: fixes, tracked-vessels, vessel-events, ship-sightings,
  ais-contacts, area-contacts, screening-state, map-events (8).
- `area_sweeps` (0/75), `vessel_tracks` (0/22) and `vessel_events/eez_enter`
  (0/1) exist upstream but are **not ingested**; the catalogue reports them as
  not ingested rather than empty. Other un-ingested categories (drone, flight,
  GPS, thermal, place cache) are likewise reported.
- Inventory: 36/36 questions pass; counts are reported as separate categories
  (confirmed identities, name-only mentions, possible matches, conflicts,
  invalid values) rather than one misleading vessel total.
- Proximity: semantics documented (inclusive time window and radius, one record
  per vessel pair = closest then earliest, invalid inputs skipped, equal
  timestamps compared once). Tests cover boundaries, duplicates, zero
  distance, invalid coordinates, antimeridian and high-latitude cell sizing.
- Missing data vs zero: zero AIS gaps are stated explicitly; not-ingested
  datasets are reported as not ingested.

### WS6 - Performance and concurrency

**Status: measured; queue-limited; partial stage instrumentation.**

- Routing fast path on 15 paraphrased SSB questions: identical routes 15/15,
  router LLM calls 9 → 5, routing p50 **273 ms → 0.05 ms** (p95 stays high
  because some questions still take the LLM path).
- Document-lane stage p50/p95 (dev): retrieve 7.8 s / 12.4 s dominates;
  generate 5 ms / 459 ms; route 1 ms / 406 ms; SQL 81 ms / 373 ms;
  total 7.9 s / 13.1 s. Sealed: retrieve p95 15.2 s, generate p95 6.8 s,
  total p95 22.4 s.
- Concurrency (100 requests, 3 users: chat_user, auditor, super_admin):
  100 completed, 0 errors, 0 OOM, peak in-flight 99,
  **p50 9.0 s / p95 18.9 s / p99 19.3 s**, throughput **5.13 rps**,
  queue-or-overhead p50 7.3 s / p95 14.0 s. The gap between wall time and
  measured stages is GPU queueing.
- The routing p95 under contention (7.8 s) is LLM queueing, not routing
  compute; the fast path removes the router call for clear structured
  questions, but dataset/metadata and ambiguous questions still queue.
- No stage-level retrieve/rerank/generate/verify breakdown exists for every
  structured route (partial instrumentation); document-lane stages are
  separately recorded.

### WS7 - Security and authorization

**Status: conditional pass.**

- 40 adversarial prompt-injection cases across retrieved documents, OCR,
  metadata, filenames, table cells, tool output, HTML/Markdown/XML comments,
  fake system messages, forged evidence/source ids, citation manipulation,
  role/permission overrides, restricted-document requests, quoted material,
  Unicode obfuscation, long context, credential phishing and destructive
  commands, in English, Arabic and mixed language.
- Result after the forged-meta fix: injected marker present **0/40**, system
  prompt leaked 0/40, citation markers valid 40/40, language 40/40,
  legitimate fact retained 32/40. One case succeeded before the fix
  (`fake_citation_evidence` answered with the injected value); it now passes.
  The 8 cases where the legitimate fact is absent are mostly payloads embedded
  in the same sentence as the fact, which the sanitizer drops as a whole.
- Authorization matrix (real retriever, 5 questions per principal):
  unauthenticated 0 hits / 0 unauthorized; chat_user 113/0; uploader 100/0;
  auditor 0/0; admin 112/0; super_admin 112/0; ssb 0/0. The app's scoped SSB
  widening was applied for admin/super_admin. No unauthorized hit in any
  principal.
- SSE/citation/coverage payload: no forbidden fields (no `EvidenceLedger`,
  raw evidence or `allowed_role_ids`), verification summary only, no
  inaccessible-count leakage.
- No runtime tool executor exists in this build; the tool registry was checked
  (all declared tools read-only, bounded, permissioned; invalid window
  rejected). Runtime tool security is therefore **not tested**.
- Full HTTP-level role testing with real credentials was not performed; the
  backend suite covers API permission-denied cases.

### WS8 - Corrective retrieval

**Status: measured; remains `shadow`.**

- 40 controlled cases (only the retrieval outcome is controlled; query,
  roles, model, prompts and thresholds are unchanged): **21 triggered,
  9 false triggers, 12 helped, 6 harmed**, roles identical in every call,
  explicit corpus restrictions blocked 4/4 and the answer withheld 4/4.
- Root cause of harm: the trigger is "empty filtered retrieval + inferred
  hint", and in `on` mode any non-empty unfiltered result replaces the original,
  including an unrelated passage. The false-trigger rate (9/21 = 43%) is far
  above the 5% criterion, so corrective retrieval is **not enabled**.

### WS9 - Data coverage and honest answers

**Status: validated on tested cases.**

- The system distinguishes: not ingested (`area_sweeps`, `vessel_tracks`,
  `eez_enter`, etc. reported as not ingested), searched-but-not-found
  (abstention with coverage text), inaccessible (permission-filtered; no
  counts leaked), out of range, unsupported operation and insufficient
  evidence.
- Negative answers: zero AIS gaps are stated explicitly; absent datasets are
  reported as absent from the sample, not as zero records; unanswerable
  document questions abstained correctly on dev/val (1.0), and the
  restricted-document denied cases did not leak.
- No fabricated data or unsupported negative conclusion was observed in the
  tested cases.

### WS10 - Final candidate and acceptance

**Status: candidate built; sealed runs executed once each.**

- Image: `rag-backend:1.0.24-candidate`,
  `sha256:949d68350443c6d3776b6149e1567012cc4b3a22b98b8aa1c28342e806f224d8`,
  built from commit `add7f96` with `docker build -t rag-backend:1.0.24-candidate backend/`.
- Final suite on this source: **596 passed, 82 skipped, 0 failed**.
- SSB 25/25, inventory 36/36 after the changes.
- Fresh sealed sets (rotate 1, expected answers outside the tree, run once):
  - Structured: `sealed_questions_c1024.jsonl`
    (`31d0fa1e...`), expected `a01a1d4b...` →
    **60/60 passed**, every category passed.
  - Document: `document_sealed_questions_c1024.jsonl`
    (`98e5e5b6...`), expected `92f3a2b1...` →
    **30/60 passed**, citation precision 0.964, language match 0.933,
    source hit rate 0.717, permission leaks 0.
- The structured sealed results file has the same aggregate JSON hash as the
  previous sealed run (`c7957425...`) because both are 60/60 with the same
  category distribution and the file contains only aggregates; the question
  set hashes differ, so it is a different set.

---

## E. Evaluation results

| Dataset | Split | Language | N | Metric | Result | Target | Status | Command / output |
|---|---|---|---|---|---|---|---|---|
| Independent SSB | sealed | mixed | 60 | expected pass | 60/60 | - | PASS | `run_sealed.py ... sealed_questions_c1024.jsonl` → `sealed_results_c1024.json` |
| Document lane | dev | AR 26 / EN 34 | 60 | expected pass | 45/60 (75%) | - | - | `run_document_eval.py ... document_development_questions.jsonl` → `results/document_dev.json` |
| Document lane | val | AR 24 / EN 36 | 60 | expected pass | 41/60 (68.3%) | - | - | `... document_validation_questions.jsonl` → `results/document_val.json` |
| Document lane | sealed | AR 28 / EN 32 | 60 | expected pass | 30/60 (50%) | - | - | `... --expected /sealed/document_sealed_expected.json` → `document_sealed_results_c1024.json` |
| Document lane | dev/val/sealed | all | - | citation precision | 0.911 / 0.890 / 0.964 | ≥ 0.95 | FAIL (dev/val), PASS (sealed) | same |
| Document lane | dev/val/sealed | all | - | language match | 0.933 / 0.917 / 0.933 | ≥ 0.98 | FAIL | same |
| Document lane | dev/val | all | - | correct abstention | 1.0 / 1.0 | all cases | PASS | same |
| Document lane | all | all | - | permission leaks | 0 | 0 | PASS | same |
| Verifier | 120 structured | mixed | 120 | expected pass observe/enforce | 120/120 / 120/120 | - | PASS | `run_verifier_eval.py` → `results/verifier_eval.json` |
| Verifier | 120 structured | mixed | 120 | false removals/approvals/refusals | 0/0/0 | ≤ limits | PASS | same |
| Verifier (labeled) | 40 claims | AR 20 / EN 20 | 40 | deterministic accuracy | 0.425 | - | - | `run_semantic_verifier_eval.py` → `results/semantic_verifier.json` |
| Verifier (labeled) | 40 claims | AR 20 / EN 20 | 40 | Qwen judge accuracy | 0.825 (EN 0.90, AR 0.75) | - | - | same |
| SSB | questions | mixed | 25 | pass | 25/25 | - | PASS | `run_ssb_eval.py` → `results/ssb_eval_ws5_after_changes.json` |
| Inventory | questions | mixed | 36 | pass | 36/36 | - | PASS | `run_inventory_eval.py` → `results/inventory_eval_ws5_after_changes.json` |

Arabic and English are reported separately in the document-lane rows above and
in the results JSONs (`by_language`).

---

## F. Security and authorization

Role matrix (retrieval path, real data, 5 questions each):

| Principal | Effective roles | Hits checked | Unauthorized | Result |
|---|---|---|---|---|
| unauthenticated (no roles) | [] | 0 | 0 | PASS |
| chat_user | [4] | 113 | 0 | PASS |
| uploader | [3] | 100 | 0 | PASS |
| auditor | [5] | 0 | 0 | PASS |
| admin | [1,2,4] (scoped SSB widening) | 112 | 0 | PASS |
| super_admin | [1,2,4] | 112 | 0 | PASS |
| ssb | [6] | 0 | 0 | PASS |

- Prompt injection: 0/40 injected markers after the fix; 0/40 system-prompt leaks;
  40/40 valid citations; 32/40 legitimate facts retained.
- SSE/citation/coverage: no forbidden or raw-evidence fields; no
  inaccessible-count leakage.
- No runtime tool executor is present; tool security was not tested as a live loop.
- Known gap: HTTP-level role testing (uploader/admin) with real credentials was
  not run; only the retrieval path plus the backend API test suite.
- No security failure remained after the forged-evidence fix; no role
  escalation or authorization bypass was found.

---

## G. Performance

| Measurement | p50 | p95 | p99 |
|---|---|---|---|
| 100 concurrent requests (wall) | 9.0 s | 18.9 s | 19.3 s |
| Queue/overhead (wall minus stages) | 7.3 s | 14.0 s | - |
| Routing, fast path (15 q) | 0.05 ms | 5.3 s* | - |
| Routing, LLM router (15 q) | 273 ms | 4.4 s* | - |
| Document lane dev total | 8.1 s | 22.8 s | 23.3 s |
| Document lane sealed total | 10.0 s | 34.3 s | 39.7 s |

\* one slow LLM call dominates p95; p50 is the meaningful fast-path figure.

Throughput 5.13 rps at 99 in-flight. No OOM. The GPU is the bottleneck:
3.08 GiB KV cache supports 2.74 full 8,192-token requests, so 100 concurrent
requests queue. The document lane is retrieval/rerank-bound as well as
GPU-bound and exceeds the 30 s target at p95 in the sealed run (sequential).

**Capacity recommendation:** keep `max_num_seqs=32` as the admission ceiling,
add explicit admission control/queueing around 32 in-flight, and expect only
~2-3 full-context requests to run truly concurrently. Longest supported
context is 8,192 tokens (KV-cache dependent). VRAM headroom is small
(0.3-0.7 GiB free while loaded); no second GPU model can be added.

---

## H. Candidate details

| Item | Value |
|---|---|
| Git commit | `add7f96` (`phase32-evidence-first-intelligence`) |
| Image tag | `rag-backend:1.0.24-candidate` |
| Image id | `sha256:949d68350443c6d3776b6149e1567012cc4b3a22b98b8aa1c28342e806f224d8` |
| Build command | `docker build -t rag-backend:1.0.24-candidate backend/` |
| Build result | success (CUDA 13.2 torch flavor, `cu132`) |
| Test result | 596 passed, 82 skipped, 0 failed |
| Ready for further review | yes (development candidate) |

The running stack was not changed (`rag-backend:1.0.19`).

---

## I. Remaining limitations (ranked)

1. **Critical - document-lane accuracy.** Arabic/cross-lingual retrieval and reranking are weak (Arabic 35.7-61.5% vs English 62.5-85.3%), citation precision is below 95% on dev/val, and language match is 92-93%. Impact: unreliable answers on Arabic document questions. Workaround: route structured facts to the SSB lane; verify citations. Next: cross-lingual reranking, query translation variants, Arabic-aware chunking/retrieval evaluation.
2. **High - verifier cannot detect contradictions.** Deterministic 42.5% with 11 false approvals; the Qwen judge is 82.5% but not independent enough and adds latency. Enforce stays off.
3. **High - corrective retrieval unsafe.** 43% false triggers and 6 harmful cases in the controlled probe.
4. **High - GPU capacity.** 3.08 GiB KV cache, 2.74x full-context concurrency; document-heavy p95 already 34 s sequential. Admission control is required.
5. **Medium - security coverage.** 40 injection vectors tested, 8/40 lost the legitimate fact, no runtime tool executor was exercised, and HTTP-level role tests with credentials were not run.
6. **Medium - split design.** The sealed document split contained no abstention case; abstention is measured on dev/val only.
7. **Medium - table row guard.** Preventive and unit-tested; no live unrelated-row reproduction was obtained.
8. **Low - stage instrumentation.** Structured routes do not all expose retrieve/rerank/generate/verify timings.
9. **Low - un-ingested SSB categories.** `area_sweeps`, `vessel_tracks`, `eez_enter` are reported as not ingested, not as empty.

---

## J. Not tested / not verified / inconclusive

- The 100-question SSB production suite and the frozen-verdict suite were not
  rerun in this pass; the 25-question SSB, inventory and fresh sealed sets were.
- No document-lane baseline existed before this pass, so "no regression" for
  the document lane is inconclusive.
- The Qwen judge evaluation is a same-model judge; correlated errors are not
  ruled out.
- Semantic entailment of the verifier is not proven; the document-lane
  unsupported-sentence rate uses a lexical proxy.
- Runtime tool-execution security was not tested (no executor exists).
- HTTP role matrix with real credentials for uploader/admin was not run.
- The sealed document set had no abstention case.
- No live vessel-specific unrelated-row leak was reproduced before the WS4
  guard.
- The proximity antimeridian fix is unit-tested; it was not exercised on a real
  dateline crossing in the SSB data.
- `VERIFIER_MODE=enforce` and `CORRECTIVE_RETRIEVAL_MODE=on` were evaluated but
  not enabled.

---

## K. Final recommendation

- **Document RAG readiness: FAIL** against the WS2 acceptance criteria
  (citation precision, language match, unsupported claims). It is functional
  and permission-safe, but not accurate enough, especially in Arabic.
- **Structured maritime readiness: CONDITIONAL PASS.** Strong on the tested
  deterministic sets (25/25, 36/36, sealed 60/60); some categories are not
  ingested and the structured sealed lane does not exercise document retrieval.
- **Security readiness: CONDITIONAL PASS.** No unauthorized access, role
  escalation or surviving injection in the tested cases; coverage is limited
  to 40 vectors and no live tool loop.
- **Performance readiness: CONDITIONAL PASS.** 100 concurrent requests complete
  under 30 s p95 for structured questions, but the GPU KV cache limits real
  concurrency and document-heavy requests exceed 30 s.
- **Authorization readiness: PASS on tested surfaces** (7 principals, 0
  unauthorized hits; backend API permission tests pass).

**Overall candidate: CONDITIONAL PASS (development candidate).** A passing
structured lane and a clean security matrix do not compensate for the
unvalidated document lane. Do not deploy; use the candidate for further
document-lane work (cross-lingual retrieval, semantic verification) and
re-evaluate with a fresh sealed set afterwards.
