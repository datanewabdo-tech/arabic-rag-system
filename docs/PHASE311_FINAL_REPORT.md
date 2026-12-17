# Phase 3.1.1 - final report

## A. Executive summary

**CONDITIONAL PASS.**

The identity-safety, referent, abstention, documentation and temporal packages are implemented and verified with no regression: 521 unit tests, 25/25 public SSB, 36/36 vessel inventory, NSPO unchanged, and the 100-question automated result improved from 93/100 to **99/100** with zero new failures. The frozen-verdict score stays 79/100 (frozen file unchanged); an 8-verdict candidate re-review gives **87/100**.

Conditions before a PASS for deployment: (1) `p_mv_nearby_en` (vessel pair search without named vessels) is not delivered, and (2) the general name-only labelling beyond the sighting branch is still open. Neither is a safety regression.

## B. Implementation

| File | Purpose |
|---|---|
| `backend/app/ssb/query.py` | deterministic routes (visits, events near, event-kind counts, categories, registry totals, documentation inventory with Qdrant verification, temporal coverage, gap cause, sighting-name lead, named-vessel lookup), identifier validation, answer states |
| `backend/app/ssb/inventory.py` | `western_digits` (Arabic-Indic/Persian) reused by the resolver |
| `backend/app/generation/pipeline.py` | referent integrity, vessel follow-ups, identity deictics/intents, named-area and proximity routing |
| `backend/app/generation/answer_state.py` | explicit answer-state constants |
| `backend/app/api/chat.py` | `answer_state` in the SSE payload (not persisted) |
| `backend/app/retrieval/search.py` | read-only `point_counts_for_version` |
| `backend/tests/test_phase31_routing.py`, `test_phase311_identity.py`, `test_ssb_query.py` | 70 targeted tests |
| `eval/ssb/run_ssb_eval.py` | evidence-state acceptance |
| `eval/tests/test_evidence_states.py` | tests for that rule |
| `eval/phase31/candidate_review_updates.json` | 8 re-review verdicts |

## C. Identity safety

* Name-only sighting matches are labelled `NAME-ONLY LEAD - NOT IDENTITY` with the record, place, time and a time-window count labelled a possible association.
* Valid identifiers join identities; invalid ones are retained but never join.
* The four real conflicting IMOs stay `IDENTITY_CONFLICT` with both MMSI and the IMO, never merged.
* Ambiguous names are clarified (`Several vessels match ...`), including before the intent gate.
* A valid checksum is treated as format evidence only.

## D. Conversation referents

| Multi-turn test | Result |
|---|---|
| MMSI turn -> "Show its history." | resolves to MSC LEA II |
| news item not supplied | INSUFFICIENT REFERENT |
| AURORA (ambiguous) -> "Show its history." | candidates first, then clarification |
| Arabic MMSI turn -> "اعرض سجلها." | resolves |
| report name-only mention -> "What is its MMSI?" | no identity assigned |

Assistant text is never used as identity evidence; only exact user-supplied identifiers are.

## E. Abstention

Nine explicit states are defined; `missing_input`, `out_of_coverage`,
`cause_not_recorded`, `relationship_unestablished`, `no_match` and
`not_retrieved` are produced by the candidate. The two evaluation mismatches are
resolved by accepting complete evidence-state answers (cause not recorded;
historical coverage) without weakening any safety check. Frozen review file
unchanged; new verdicts are separate.

## F. Documentation

Registry facts and Qdrant verification are now reported separately:
`reports/README.md` VERIFIED SEARCHABLE (3 points), `schema.sql` VERIFIED
SEARCHABLE (6 points), `README.md` and `DATA_DICTIONARY.md` NOT SEARCHABLE
(needs_review). Without a Qdrant verifier the answer says SEARCHABILITY NOT
VERIFIED. Nothing was made searchable.

## G. Temporal coverage

Per-dataset authoritative timestamp fields with separate meanings, e.g. fixes
`at` 2026-11-10 -> 2026-12-15; vessel-events `occurred_at` 2026-12-08 -> 2026-12-15
and `sent_at` 08:06 -> 06:48; ship-sightings `posted_at` 2024-11-11 -> 2026-12-13,
`seen_at` 2026-10-28 -> 2026-12-14, `collected_at` 2025-06-13 -> 2026-12-14.
GNSS questions state that `observations/gps` is not ingested. Coverage is never
extrapolated between datasets.

## H. Regression

Backend 521 passed / 52 skipped; 25/25; 100-question automated 99/1; frozen
79/100; re-review 87/100; inventory 36/36; NSPO 62 page 100. Per-question table
in `PHASE311_REGRESSION_RESULTS.md`. No correct answer regressed.

## I. Performance

100-question set p50 0.43 s / p95 19.72 s (baseline 0.51 / 17.43). Deterministic
inventory answer about 1 s; full structured scan 0.5 s. The p95 difference is
LLM-answer variance, not a new slow path.

## J. Production isolation

`rag-backend:1.0.12` (`sha256:dcd7a733c9be0bae38351a1649074ee785370c79607f8e0c91eea88f1eaa6fa8`)
runs the api and worker; api healthy, frontend healthy, `/api/health` 200,
database revision `5d2c9a7b41e0`, 1037 documents, 12081 chunks, 194 tables,
8913 Qdrant points. Nothing was deployed, restarted, migrated, ingested or
changed; the temporary clone was removed.

## K. Candidate

| Item | Value |
|---|---|
| Branch | `phase311-identity-abstention` (from `bb9603c`) |
| Code commit | `a3c7189` |
| Image | `rag-backend:1.0.15-candidate` |
| Digest | `sha256:8ae8d32d855ba1784f69499dad55f5ea34a4336db85f308e59d88b329db2af0f` |
| Python / torch | 3.12.15 / 2.15.0+cu132 |

## L. Remaining limitations

* `p_mv_nearby_en`: no all-vessel proximity search without named vessels.
* Name-only labelling is deterministic for sighting questions; the generic metadata route can still omit it.
* Referent extraction is identifier-based; an unambiguous name cannot be reused for a follow-up without an identifier.
* Structured-table grants remain role-dependent (Phase 2.8 finding); the structured-table scope decision is still pending.
* 49 SSB documents are `needs_review`.
* Cross-lingual reranker calibration is unchanged (preparation only in 3.1).
* Coverage questions scan the tables (~1 s).

## M. Next-phase recommendation

Before Phase 3.2 (cross-dataset associations), close the two conditions:
1. implement the all-vessel proximity query or explicitly narrow the capability,
2. add a general post-check that any name-only mention in an answer carries a NOT-identity label,
and decide the structured-table permission scope. Then the approved cross-dataset
association design (`PHASE31_CROSS_DATASET_JOIN_DESIGN.md`) can be implemented and
evaluated. Deployment of `1.0.15-candidate` requires separate approval.
