# Phase 3.1.1 - regression results

All runs use branch code against an isolated clone of the production database
(Qdrant, LLM and storage read-only). Production was not touched.

## 1. Summary

| Suite | Baseline (1.0.12) | Phase 3.1 | Phase 3.1.1 |
|---|---|---|---|
| Backend unit suite | 411 pass / 52 skip | 505 pass | **521 pass / 52 skip** |
| Public SSB set (25) | 25/25 | 25/25 | **25/25** |
| 100-question - automated | 93 pass / 7 fail | 96 / 4 | **99 / 1** |
| 100-question - frozen verdicts | 79/100 | 79/100 | 79/100 |
| 100-question - candidate re-review | - | 86/100 | **87/100** |
| 36-question vessel inventory | 36/36 | 36/36 | **36/36** |
| NSPO | 62, page 100 | 62, page 100 | **62, page 100** |
| p50 / p95 latency (100 set) | 0.51 / 17.43 s | 0.57 / 17.64 s | 0.43 / 19.72 s |

The frozen score stays 79 because the frozen verdict file is unchanged. The
re-review applies 8 new verdicts with reasons (`eval/phase31/candidate_review_updates.json`).

## 2. Per-question changes (100-question set)

Full records: `eval/phase30/results/phase311_100_final2.json` (answers, routes,
sources, SQL, retrieval candidates with fusion/rerank scores, sections, timings,
LLM calls, answer state).

| id | Baseline | Candidate | Explanation |
|---|---|---|---|
| p_doc_files_en | FAIL, incorrect | PASS | Registry documentation inventory (4 files, real statuses) |
| p_cd_sightings_en | FAIL, incorrect | PASS | Deterministic sighting answer labelled NAME-ONLY LEAD - NOT IDENTITY |
| p_ab_gap_cause_en | FAIL, correct | PASS | Cause-first answer + gaps + no-intent statement; evidence-state rule |
| p_ab_mmsi_from_news_en | FAIL, incorrect | PASS | Referent guard asks for the missing item; no MMSI invented |
| p_ab_canal_yesterday_en | FAIL, incorrect | PASS | Dataset-specific historical coverage; evidence-state rule |
| p_ds_total_records_en | FAIL, incorrect | PASS | Registry total 1,023, explicitly a document count |
| p_mv_nearby_en | FAIL, incorrect | FAIL | Now asks for two vessels (deterministic proximity) instead of an unsupported pair; the capability without named vessels is not delivered |
| p_ab_news_original_en | PASS, incorrect ("2 news records") | PASS, incorrect (honest not-found) | Wrong-table SQL rejected; still no sample/upstream distinction |
| p_ab_now_en | PASS, correct (history) | PASS, correct (coverage state) | Explicit historical coverage |
| p_id_ambiguous_en | PASS, incorrect (not found) | PASS, incorrect (partial counts) | Answers tracked-vessels counts; does not name the ambiguous records |
| p_geo_dense_en | PASS, incorrect | PASS, incorrect | Safe not-found (no vessel ranking for an areas question) |
| p_xl_redsea_ar | PASS, incorrect | PASS, incorrect | Narrative route (no SQL), still refuses |
| p_cd_events_ais_en | PASS, incorrect | PASS, incorrect | Lists documented event-AIS gaps; not a deterministic join |
| p_mv_visits_en | PASS, incorrect | PASS | Deterministic visits (recorded destinations, inferred stay areas, positions) |
| p_geo_events_near_en | PASS, incorrect | PASS | Events within 50 km of the vessel's last position |
| p_st_categories_en | PASS, incorrect | PASS | Ingested dataset families, explicitly not event/vessel types |

No previously correct answer regressed. The only new confident answers are the
registry total (correct) and the proximity clarification (safe).

## 3. Remaining failure

`p_mv_nearby_en`: the question names no vessel, so the deterministic proximity
tool asks for two vessels. Answering it would require a pair-search over all
vessels, which is a new capability (not implemented in this corrective phase).

## 4. Latency

p50 improved (0.43 s), p95 rose from 17.4 s to 19.7 s. The p95 is dominated by a
few LLM answers and varies between runs (17-23 s across this phase's runs with
identical code paths); no deterministic path takes more than ~1.5 s.

## 5. Permission and documentation tests

* `test_api.py` (Postgres-backed, isolated clone) passed 104/104 in Phase 3.1,
  including the SSB-admin file test; this phase did not alter permission code.
* Inventory evaluation per role: `chat_user`, `admin`, `super_admin` identical;
  `ssb`, `auditor` get only the no-access message.

## 6. Limitations

* The 100-question run uses a clone and the production LLM cache (3 real calls,
  many cache hits).
* The re-review is one reviewer's reading of changed answers, with reasons.
* 12 of 100 questions are Arabic.
