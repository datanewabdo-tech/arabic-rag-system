# Phases 3.2-3.6 - known limitations

Honest list of what is not done or not proven. Statuses: `IMPLEMENTED_AND_VERIFIED`, `IMPLEMENTED_NOT_FULLY_VERIFIED`, `AUDITED_ONLY`, `DEFERRED`, `BLOCKED`.

## Retrieval (Phase 3.2)

* Cross-lingual Arabic-English reranker calibration: AUDITED_ONLY; the labelled probe set and experiment design exist, no threshold was changed.
* Exact identifier retrieval in the document lane (a dedicated payload/filter): IMPLEMENTED_NOT_FULLY_VERIFIED - BM25 tokens only.
* `Coverage` attached to `SearchResult` and every answer: IMPLEMENTED_NOT_FULLY_VERIFIED (planner tools only).
* Controlled corrective retrieval: DEFERRED.
* Retrieval metrics (precision/recall/MRR/nDCG): DEFERRED.

## Evidence model (Phase 3.3)

* Relational evidence tables and migration: DEFERRED - the ledger is in memory.
* Extraction-level provenance (bbox, OCR quality, source hash) in evidence items: DEFERRED.
* Bi-temporal queries over stored evidence: AUDITED_ONLY (fields exist in the ledger model).

## Verifier (Phase 3.4)

* Not wired into the answer path: IMPLEMENTED_NOT_FULLY_VERIFIED.
* One constrained correction loop: DEFERRED.
* Not all nine answer states are produced on every path; `not_permitted` and `not_ingested` only where authoritative metadata exists.

## Planner (Phase 3.5)

* LLM-based tool selection: DEFERRED (deterministic only).
* Prompt-injection regression tests: DEFERRED with the LLM planner.
- Multi-part decomposition is regex-based and can miss unusual wording.
* Planner trace is not exposed through the API.

## Maritime investigations (Phase 3.6)

* `investigate()` is implemented and probed but not exposed in the chat API or a CLI.
* Cross-dataset association: DEFERRED (design only).
* Temporal as-of/recorded-time investigations: AUDITED_ONLY.
* Report investigations combine lanes only in the sense of separate sections; not yet wired.

## Data and operations

* 49 SSB observation documents remain `needs_review` (script-unaware quality checks for Russian/Ukrainian/Persian).
* Structured-table role scope is still a user decision.
- Two simultaneous users push p95 to about 31 s (above the 30 s target).
* English-only variant of the deception question fails cross-lingual retrieval.
* Vessel names in the source are noisy; invalid identifiers are reported, never repaired.

## Not started

Graph RAG, any graph database, PostGIS/AGE, a new embedding model, multi-vector retrieval, HyDE, Self-RAG, an agent framework.
