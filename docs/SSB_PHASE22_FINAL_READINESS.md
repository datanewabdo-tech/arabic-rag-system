# SSB Phase 2.2 - final readiness

Status of the SSB sample integration after the Phase 2.2 corrections.
No full ingestion, deployment, restart or sealed run was performed.

## 1. Evidence summary

| Measurement | Phase 2.1 | **Phase 2.2** |
|---|---|---|
| Public SSB evaluation | 22/22 (25 not yet) | **25/25** |
| Existing 24-question regression | 22/24 | **22/24** |
| Abstention set | 12/12 | **12/12** |
| Completeness set | 12/13 | **12/13** |
| Full backend suite | 417 passed / 51 skipped / 1 failed | **421 passed / 51 skipped / 1 failed** |
| Independent AIS/geo values | verified | **re-verified, identical** |
| Candidate image with SSB code | absent | **`rag-backend:1.0.8-candidate` built and verified (not deployed)** |

The single failing test is the known pre-existing parsing/corpus failure
(`eval/tests/test_parse_corpus.py::test_every_text_fact_extracted`, one missed
Arabic fact in a restricted PDF) - reproduced, unchanged, not SSB-related.

## 2. Criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Dataset discovery | **PASS** | 5/5 discovery items (EN/AR), deterministic catalogue |
| 2 | Dataset completeness | **PASS** | catalogue of 53 datasets merged with the registry; not-ingested, derived, duplicates and operational views |
| 3 | Movement-history routing | **PASS** | 3/3 movement items, EN/AR variants, relative periods |
| 4 | Vessel identity resolution | **PASS** | identity + ambiguity items; counts now labelled by dataset |
| 5 | AIS statistical accuracy | **PASS** | independently recomputed: 8,250 fixes, 22 vessels, median 51.0, max 4,869, 1,921.665 km, 5 gaps |
| 6 | Geographic calculations | **PASS** | radius, bbox, haversine, invalid coordinates, undocumented boundary |
| 7 | Time-aware proximity | **PASS** | requires time AND distance; labelled possible association |
| 8 | Cross-dataset associations | **PARTIAL** | exact identifiers + clearly labelled name-based leads and time-window counts; no general graph |
| 9 | Arabic/English functionality | **PARTIAL** | 3 Arabic items pass (2 prior + 1 new inventory), 22 English items; broader Arabic coverage not measured |
| 10 | Evidence citations and provenance | **PARTIAL** | record answers cite `[n]` and the dataset; the inventory cites `dataset_catalog.json` (a real inventory record) rather than a source document |
| 11 | Abstention and uncertainty | **PASS** | unknown MMSI, sparse month, invalid coordinates, undocumented boundary; abstention set 12/12 |
| 12 | Permissions | **PASS** | chat_user sees; no roles/unknown role see nothing; needs_review excluded |
| 13 | Authenticated concurrency isolation | **DEFERRED** (by instruction) | future production-hardening task; not counted against readiness |
| 14 | `needs_review` handling | **PASS** | 51 versions classified and documented; nothing re-processed |
| 15 | Existing-corpus regression | **PASS** | 22/24 (baseline 21/24), 12/12, 12/13 |
| 16 | Full test-suite health | **PASS** | 421/51/1 with the known failure |
| 17 | Sealed evaluation readiness | **NOT TESTED** | procedure documented; not authorised to execute |
| 18 | Backup and rollback readiness | **PASS** | verified backup 7/7 checksums; rollback documented |
| 19 | Production-image readiness | **PARTIAL** | candidate image built and verified; not deployed (needs `DEPLOY`) |

Counts: 11 PASS, 4 PARTIAL, 1 DEFERRED, 1 NOT TESTED, 0 FAIL.

## 3. Classification

**READY FOR FULL INGESTION REVIEW.**

Rationale: every full-ingestion-relevant criterion passes or is a documented
partial that does not affect ingestion correctness; the only NOT TESTED item is
the sealed final evaluation, which by policy runs once, last, after the full
ingestion; authenticated concurrency is explicitly deferred.

This is **not** a deployment-readiness statement: the running image
(`rag-backend:1.0.7`) still does not contain the SSB code. The verified
candidate image `rag-backend:1.0.8-candidate` exists locally but has not been
deployed, and deployment requires `DEPLOY`.

## 4. Remaining blockers and conditions

| Blocker | Blocks | What closes it |
|---|---|---|
| Full ingestion not authorised | full corpus | `GO FULL` |
| Sealed evaluation not executed | final independent measure | separate authorisation after full ingestion |
| Candidate image not deployed | production use | `DEPLOY` (rebuild from the final commit first) |
| Cross-dataset joins limited | richer intelligence questions | a later phase with its own evaluation |
| Hebrew text not indexed | 3 records | decision on Hebrew support |
| Authenticated concurrency test | production hardening | isolated environment + temporary test user (deferred) |

## 5. What is implemented vs. deferred

* **Implemented and tested:** vessel identity labelling, dataset inventory and
  provenance, name-based association leads, broader movement variants,
  statistics, geographic and proximity intents, event counts, script-aware
  plausibility.
* **Independently verified:** AIS/geo numbers, permissions, corpus isolation
  (regression), sealed dataset hash.
* **Deferred:** authenticated concurrency isolation; sealed evaluation;
  full ingestion; deployment; live synchronization.
* **Not implemented (documented):** Arabic headline-aware quality rule (proposal
  only), general graph associations, Hebrew support, map frontend.

## 6. Git

Branch `fix/phased-final-readiness`; Phase 2.2 commit (see the final response).
Changed files are listed in the final response and in
`SSB_PHASE22_CORRECTIONS.md`.
