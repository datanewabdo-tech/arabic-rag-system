# SSB sample - evaluation report

Pilot results first; the full-sample evaluation follows after the `GO FULL` phase.
Companion documents: `SSB_SAMPLE_ASSESSMENT.md`, `SSB_INGESTION_DESIGN.md`.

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
| Ready | 970 |
| needs_review | 51 (49 non-AR/EN records + README.md + DATA_DICTIONARY.md units with Markdown code spans) |
| Failed | 0 |
| Re-run duplicates | confirmed (a second run registers nothing new) |
| Ingestion | records/tables fast; the image-heavy reports dominated (CPU VLM) |

All records are tagged `corpus=ssb` and visible to `chat_user` only through the
normal permission filter. No existing document, chunk or point was touched.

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

The sealed 25 % (`sealed.jsonl`) is run separately at the end and reported as an
aggregate; it was never used to tune.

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

Pending: one- and two-user tests during and after ingestion.

## 6. Failures and root causes

Pending.

## 7. Limitations

* 49 of the 1,000 pilot records are flagged `needs_review` by the existing
  plausibility checker (Ukrainian, Russian, Persian text, and a few short Arabic
  items). They are stored but not indexed - the check refuses non-Arabic/English
  scripts rather than indexing what it cannot validate. Not a silent loss.
* The sample caps each SSB kind (manifest `sampledCaps`); counts are sample
  counts, never the original store totals (`fullCountsByKind`).

## 8. Recommendation

Pending.
