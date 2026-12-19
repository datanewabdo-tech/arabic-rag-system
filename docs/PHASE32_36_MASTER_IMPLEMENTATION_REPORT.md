# Phases 3.2-3.6 - master implementation report

Branch `phase32-evidence-first-intelligence` (from `dc9e07f`), commit
`977c71e`. Candidate `rag-backend:1.0.20-candidate` =
`sha256:5203e6c201e765b0983bd32908e5927a6c0cde3238441589f1c8d8ffff774688`.
Deployed baseline untouched: `rag-backend:1.0.19` =
`sha256:4007a1d9e6bb…`, DB revision `5d2c9a7b41e0`, 1,037 documents / 12,081
chunks / 194 tables / 8,913 Qdrant points.

This report is deliberately not a success report: several phase items are
deferred, and each feature is marked with its real status.

## 1. What existed before

FastAPI + PostgreSQL + Qdrant + Redis/Valkey + RQ, DuckDB tables, BGE-M3 dense
and BM25 sparse with RRF, bge-reranker-v2-m3, Qwen3-8B-AWQ (thinking disabled),
parent/child chunks, role-filtered retrieval (`document_roles` + Qdrant payload),
the SSB deterministic layer (dataset inventory, vessel/fix history, gaps,
distance, radius/box, proximity, event association, vessel/identifier inventory,
documentation and temporal coverage answers), answer states, the identity
post-check, the per-process identity-index cache, the LLM cache, and the
evaluation harness (25-question, 100-question, 36-question inventory, sealed 64,
Arabic 11).

## 2. Feature status

| Phase item | Status | Evidence / reason |
|---|---|---|
| 3.2.1 retrieval audit | IMPLEMENTED_AND_VERIFIED | PHASE30/31 audits (flow, failure classes) |
| 3.2.2 Arabic normalization | IMPLEMENTED_AND_VERIFIED | `app/core/arabic.py` already normalizes alef/hamza forms, diacritics, tatweel, Arabic-Indic digits, NFKC; unit probes in PHASE30 |
| 3.2.3 exact identifier channel | IMPLEMENTED_AND_VERIFIED (structured lane) | validated MMSI/IMO resolution (`_find_vessel`, check digit, Arabic-Indic digits), planner tool `exact_identifier`, invalid identifiers rejected explicitly |
| 3.2.3 exact identifier channel (document lane) | IMPLEMENTED_NOT_FULLY_VERIFIED | identifiers rely on BM25 tokens; no dedicated Qdrant identifier payload/filter was added |
| 3.2.4 cross-lingual retrieval | AUDITED_ONLY | measured limitation (EN->AR reranker scores 0.03-0.09); bilingual labelled probe + design exist (PHASE31); no threshold change authorized |
| 3.2.5 coverage object | IMPLEMENTED_NOT_FULLY_VERIFIED | `app.evidence.model.Coverage` used by every planner tool; not yet attached to `SearchResult` or every answer |
| 3.2.6 controlled corrective retrieval | DEFERRED | not implemented in this pass |
| 3.2.7 retrieval evaluation metrics | DEFERRED | the labelled bilingual set exists; precision/recall/MRR/nDCG sweep not run |
| 3.3 relational evidence model | AUDITED_ONLY / DEFERRED | evidence is an in-memory typed ledger (`app/evidence/model.py`); no new PostgreSQL tables or migration were created. The existing schema was not changed |
| 3.3 identity resolution | IMPLEMENTED_AND_VERIFIED (existing) | the SSB inventory's identifier-first union-find, conflicts never merged |
| 3.4 evidence ledger | IMPLEMENTED_AND_VERIFIED (unit) | typed items, valid/recorded time, provenance, coverage, summary |
| 3.4 claim verifier | IMPLEMENTED_AND_VERIFIED (unit) | numbers, identifiers and citations checked against the ledger; `supported_only` removes unsupported sentences |
| 3.4 verifier in the answer path | IMPLEMENTED_NOT_FULLY_VERIFIED | the classes are not yet wired into `QueryPipeline` |
| 3.4.6 answer states | IMPLEMENTED_NOT_FULLY_VERIFIED | 9 states defined, most produced by deterministic paths; `not_permitted`/`not_ingested` only where authoritative metadata exists |
| 3.5 tool registry | IMPLEMENTED_AND_VERIFIED | `app/planning/registry.py`: 9 typed tools with schemas, permission, limits |
| 3.5 bounded planner | IMPLEMENTED_AND_VERIFIED (deterministic) | max 6 tool calls, Pydantic validation, per-tool timeouts, read-only, trace |
| 3.5 LLM-based planning | DEFERRED | deterministic decomposition only |
| 3.5 prompt-injection tests | DEFERRED | no LLM planner retrieves instructions yet |
| 3.6 investigation composer | IMPLEMENTED_NOT_FULLY_VERIFIED | `investigate()` groups results into the six required sections with coverage; probed on real data, not yet exposed in the chat API |
| 3.6 cross-dataset association | DEFERRED | design only (PHASE31_CROSS_DATASET_JOIN_DESIGN) |

## 3. What was reused

Every tool calls existing code: the SSB inventory (`build_inventory`,
`name_identity_index`), `load_ssb_tables`, `_find_vessel`, `_history_answer`
data, `_all_vessel_proximity`, `dataset_inventory`, `_dataset_coverage`, the
document `Retriever`, the role model, and `app.generation.safety.numbers`.

## 4. What changed

| File | Purpose |
|---|---|
| `backend/app/evidence/model.py` | FactType, Provenance, EvidenceItem, Coverage, EvidenceLedger |
| `backend/app/evidence/verify.py` | deterministic claim verification and supported-answer reduction |
| `backend/app/planning/registry.py` | typed tool catalogue |
| `backend/app/planning/planner.py` | bounded planner, tool execution, trace, `investigate()` |
| `backend/tests/test_evidence_ledger.py`, `test_planner.py` | 14 tests |

No model, embedding, reranker, threshold, permission, chunking or Qdrant change.
No database change.

## 5. Test results

* Full backend suite: **564 passed, 57 skipped, 0 failed**.
* New tests: 14 (ledger/coverage/verifier 8, planner 6).
* Planner integration probe (read-only, real data): 4 tools for a multi-part
  vessel question (conflicts 2.47 s, identifier 0.31 s, events 0.64 s,
  history 0.51 s; total 3.93 s), inventory 0.67 s, proximity 0.45 s with the
  requested 72 h / 120 min / 500 km parameters parsed.

## 6. Evaluation results

The existing evaluation sets were **not** rerun on this branch: the new code is
not wired into the answer path, so it cannot change chat answers. The last
verified results remain 25/25 public SSB, 36/36 inventory, 100-question 99/100
automated (frozen 79, re-review 90), sealed 50/64, Arabic 11/11 - all from
1.0.19/3.1.3. No new independent evaluation set was created for the
ledger/verifier/planner in this pass. This is a documented gap.

## 7. Performance

The evidence and planning work is CPU-only and bounded: 9,969 observations
scanned by the inventory tool in 0.67 s; the identity index (cached per process)
in 0.002 s after the first build; proximity with the candidate cap in 0.45 s;
4-tool investigation 3.9 s. No chat latency change because the planner is not in
the chat path.

## 8. Security implications

* Tools are read-only and receive the caller's role ids; SSB reads go through
  `document_roles` (and the Phase 2.7 permission), never around it.
* Tool arguments are Pydantic-validated; unknown tools and invalid arguments are
  recorded as failed steps, not executed.
* Bounded: max 6 tool calls, per-tool result limits, candidate caps.
* No arbitrary SQL or code execution: SQL-looking strings are never executed by
  the planner.
* No new cache or datastore, so no new authorization scope.
* Prompt injection is not yet testable because the planner does not feed document
  text to an LLM for tool selection (deferred with the LLM planner).

## 9. Known limitations

* Evidence model is in memory only; no relational evidence tables, no migration.
* Verifier not wired into the answer path; no correction loop.
* Planner is deterministic and does not use the LLM; multi-part decomposition is
  regex-based.
* Cross-lingual retrieval remains the measured weak point.
* Document-lane exact identifier channel not separate from BM25.
* Corrective retrieval, retrieval metrics, prompt-injection tests deferred.
* 49 SSB observation documents remain `needs_review`.

## 10. Remaining work

Wire the verifier into `QueryPipeline` with a one-correction budget; attach
`Coverage` to `SearchResult` and the SSE payload; implement the one corrective
retrieval attempt; build the relational evidence tables as an additive,
clone-tested migration; add the LLM planner only after injection tests; run the
bilingual calibration experiment; extend the sealed/Arabic sets.

## 11. Rollback

This branch changes no persistent data and no deployed image. To abandon it:
stay on `rag-backend:1.0.19` (nothing to restore), or discard the branch. The
candidate `1.0.20-candidate` is not deployed. Any future deployment rolls back
by setting `RAG_BACKEND_IMAGE=rag-backend:1.0.19` and recreating api/worker.
