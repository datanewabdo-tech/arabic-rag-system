# SSB sample - evaluation report

Pilot results first; the full-sample evaluation follows after the `GO FULL` phase.
Companion documents: `SSB_SAMPLE_ASSESSMENT.md`, `SSB_INGESTION_DESIGN.md`.

> Follow-up: the corrections and the expanded evaluation are in
> `SSB_PHASE2_READINESS_REPORT.md`, `SSB_PHASE2_EVALUATION_REPORT.md` and
> `SSB_PHASE2_TECHNICAL_CHANGES.md`. The numbers below are the pilot as run.

## 1. Environment

* Deployed stack `rag-prod` on `rag-backend:1.0.7` (commit `ce6317c`); the SSB
  code runs from a read-only code overlay in the api container (not deployed).
* SSB sample: `D:\Rag project\CHINA\SSB-RAG-Sample`, copied byte-identically
  into the container for ingestion (verified SHA-256 of four representative
  files).
* Models, retrieval configuration, GPU configuration: unchanged.

## 2. Pilot ingestion

Plan: 1,000 narrative records (stratified over 19 kinds), 11 canonical
reports, 4 documentation files, 8 structured tables (1,023 items).

| Measure | Result |
|---|---|
| Items in plan | 1,023 |
| Registered | 1,023 |
| Ready | **972** |
| needs_review | **51** (49 non-AR/EN records + 2 documentation files with Markdown code-span units) |
| Failed | 0 |
| Chunks stored | 10,639 |
| Qdrant points (`corpus=ssb`) | 7,998 (main corpus unchanged: 915) |
| Storage | 294 MB total (was 197 MB) |
| Re-run duplicates | confirmed - a second run registers nothing new |
| Ingestion | records and tables fast; the image-heavy reports dominated (CPU vision model) |

All versions carry `file_metadata.corpus = ssb` and their SSB provenance
(`ssb.id`, timestamps, source, coordinates, vessel ids). Records are visible to
`chat_user` through the normal role filter; a role-less user sees nothing. No
existing document, chunk or point was touched.

One integration defect was found and fixed during the pilot: `ParseStage`
replaced `file_metadata` (losing the provenance); it now merges, and a
`--refresh-metadata` pass restored the 1,023 already-ingested versions.

## 3. SSB evaluation (pilot)

`eval/ssb/run_ssb_eval.py` on `questions.jsonl`, as the real `chat_user` role:

| # | Item | Route | Result |
|---|---|---|---|
| 1 | `doc_datasets_en` | metadata | **FAIL** - dataset kinds incomplete (no news/gps) |
| 2 | `doc_timestamps_en` | compare | PASS |
| 3 | `vessel_identity_en` | fact | PASS (MMSI + IMO) |
| 4 | `vessel_fix_count_en` | table_calc (deterministic) | PASS (0.6 s) |
| 5 | `vessel_history_dec_en` | table_calc (deterministic) | PASS (0.5 s) |
| 6 | `vessel_gaps_en` | table_calc (deterministic) | PASS |
| 7 | `vessel_history_november_en` | table_calc (deterministic) | PASS - honest "no AIS fixes" |
| 8 | `vessel_unknown_abstain_en` | fact | PASS - refusal for an unknown MMSI |
| 9 | `vessel_count_ar` | table_calc (deterministic) | PASS - Arabic answer (cross-language) |
| 10 | `ais_gap_events_en` | table_calc | PASS after the deterministic event counter (0.24 s) |

**9/10** with the final code (the `doc_datasets_en` routing gap remains, see §6).
The vessel/AIS items answer in under a second because the deterministic layer
runs before any generation.

The sealed 25 % (`sealed.jsonl`) was run once at the end:

| Sealed set | Result |
|---|---|
| 3 items (2 vessel-movement, 1 vessel-statistics) | **1/3 passed** |

It was never used to tune; by policy its per-item failures are not analysed for
implementation. The aggregate shows the two open areas: movement-history
variants and corpus-wide vessel statistics (see §6).

## 4. Existing-source regression

The 24-question live set was re-run while the pilot was ingesting, with
corpus-aware retrieval active over the SSB points already in the collection:

| Build | Result |
|---|---|
| 1.0.6 baseline (re-run 2026-12-16) | 20/24 |
| Phase D final code, before the SSB pilot | 21/24 |
| **Phase D code + SSB pilot corpus, corpus-aware retrieval** | **22/24** |

No existing-source question regressed. The two failures
(`vat_construction_crude_ar`, `rsf_total`) also fail on 1.0.6. Latency under
ingestion load: p50 16.2 s, p95 26.0 s, max 37.7 s (the ingestion was saturating
the CPU; single-user idle latency is much lower).

## 5. Responsiveness

* One user during ingestion: a chat question answered correctly while the CPU
  vision model was ingesting (CLI wall time 51.9 s includes one-time model
  loading; the pipeline itself answered normally).
* Two users concurrently (CLI, after ingestion): both completed; pipeline
  totals 8.6 s (IMF/table question) and 25.1 s (SSB movement question, of which
  21.8 s retrieval under contention). No failure, no queue error.
* The 24-question regression during ingestion: p50 16.2 s, p95 26.0 s - under
  the 30 s target except one 37.7 s outlier; idle latency is lower.

## 6. Failures and root causes

| Failure | Root cause | Status |
|---|---|---|
| `doc_datasets_en` (public eval) | the router chose `metadata`; the answer enumerated SSB documents instead of the dataset kinds described in the README | open - needs a documentation-content routing hint or README-aware metadata answers |
| Sealed SSB 1/3 (aggregate) | movement-history variants and corpus-wide vessel statistics are not all wired to deterministic functions yet | open - by policy not analysed on individual sealed items |
| 49 non-indexed pilot records | the existing plausibility checker rejects Ukrainian/Russian/Persian text (and a few short Arabic items) as implausible | documented limitation - refuses rather than indexing unvalidated text |
| README/DATA_DICTIONARY `needs_review` | Markdown code spans (`gps-event`, `documents.jsonl`) trip the "symbols inside words" heuristic | documented limitation - most units are still indexed |

No failure was hidden or reclassified: the existing-source regression is 22/24
and the two misses also fail on 1.0.6.

## 7. Limitations

* 49 of the 1,000 pilot records are flagged `needs_review` by the existing
  plausibility checker (Ukrainian, Russian, Persian text, and a few short Arabic
  items). They are stored but not indexed - the check refuses non-Arabic/English
  scripts rather than indexing what it cannot validate. Not a silent loss.
* The sample caps each SSB kind (manifest `sampledCaps`); counts are sample
  counts, never the original store totals (`fullCountsByKind`).
* The pilot code ran from a read-only overlay on the 1.0.7 deployment; it is not
  in the running image. Deploying it needs the `DEPLOY` instruction.
* Geographic and proximity *question intents* are not wired yet (the functions
  exist and are tested).
* AIS coverage is very uneven (4 fixes in November across the sample), so
  movement answers for many vessels are honest coverage statements, not routes.

## 8. Recommendation

The pilot integration works: 1,023 SSB items ingested through the production
pipeline, 0 failures, shared knowledge base, corpus-aware retrieval with no
existing-source regression (22/24), deterministic vessel/AIS answers in under a
second, and 9/10 on the public SSB questions. The full backend suite is
**407 passed, 51 skipped, 1 failed** - the one failure is the known
pre-existing parsing/corpus environment failure (identical on the Phase C
baseline), and the new SSB tests (33) all pass. Before the full ingestion
(`GO FULL`) I recommend closing the documentation routing gap and wiring the
remaining deterministic intents; the `review_ok`-style data repairs and the full
66,300-record ingestion need explicit authorisation. The sealed SSB score
(1/3) is reported honestly as the current independent measure.

## 9. Rollback

See `docs/SSB_ROLLBACK.md` (source-scoped, application functions only, existing
data untouched).
