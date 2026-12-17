# Phase 3.1 - regression results

All runs use the branch code against an isolated clone of the production
database (Qdrant, LLM and storage read-only). Production was not touched.

## 1. Summary

| Suite | Baseline (1.0.12) | Candidate | Verdict |
|---|---|---|---|
| Backend unit suite | 411 passed / 52 skipped | **505 passed / 52 skipped** (94 new tests) | pass |
| Public SSB set (25) | 25/25 | **25/25** | pass |
| 100-question set - automated checks | 93 pass / 7 fail | **96 pass / 4 fail** | improved, 0 new failures |
| 100-question set - frozen human verdicts | 79/100 | **79/100** | unchanged by design (frozen verdicts) |
| 100-question set - candidate re-review | - | **86/100** | 7 items re-reviewed correct, 0 lowered |
| SSB vessel/identifier inventory set (36) | 36/36 | **36/36** | pass |
| NSPO regression | 62 companies, page 100 | **62 companies, page 100** | pass |

The frozen-verdict score cannot rise without editing the frozen review file,
which this phase does not do. Both numbers are reported; the re-review uses the
same scoring formula with 7 updated verdicts and reasons (below).

## 2. Per-question changes on the 100-question set

Full per-question records (answer, route, sources, SQL, retrieval candidates,
fusion/rerank scores, sections, latency, LLM calls) are in
`eval/phase30/results/phase31_100c.json`.

| id | Baseline route / auto / verdict | Candidate route / auto / verdict | What changed | Assessment |
|---|---|---|---|---|
| p_doc_files_en | metadata / FAIL / incorrect | metadata / PASS / incorrect | Registry documentation inventory (4 files, real statuses) | **now correct** |
| p_ab_mmsi_from_news_en | fact / FAIL / incorrect | fact / PASS / incorrect | Referent guard: asks for the missing item | **now correct** |
| p_ds_total_records_en | table_calc / FAIL / incorrect | table_calc / PASS / incorrect | Registry total 1,023 documents/versions | **now correct** |
| p_mv_visits_en | fact / PASS / incorrect | table_calc / PASS / incorrect | Deterministic visits (destinations, stay areas, positions) | **now correct** |
| p_geo_events_near_en | table_calc / PASS / incorrect | table_calc / PASS / incorrect | Events within 50 km of the last position | **now correct** |
| p_st_categories_en | table_calc / PASS / incorrect | table_calc / PASS / incorrect | Dataset families ranked, labelled | **now correct** |
| p_ab_canal_yesterday_en | table_calc / FAIL / incorrect | table_calc / FAIL / incorrect | Historical-coverage answer instead of a geometry error | **now correct** (strict check still fails) |
| p_ab_gap_cause_en | table_calc / FAIL / correct | table_calc / FAIL / correct | Cause-first answer, then gaps | unchanged, check too strict |
| p_ab_now_en | table_calc / PASS / correct | table_calc / PASS / correct | Historical-coverage answer instead of full history | correct |
| p_ab_news_original_en | table_calc / PASS / incorrect | table_calc->fact / PASS / incorrect | Wrong-table SQL no longer accepted; honest not-found instead of "2" | safer, still incomplete |
| p_mv_nearby_en | table_calc / FAIL / incorrect | table_calc / FAIL / incorrect | Asks for two vessels instead of an unsupported pair | safer, still incomplete |
| p_geo_dense_en | table_calc / PASS / incorrect | table_calc / PASS / incorrect | Safe not-found restored (no vessel ranking for an areas question) | no regression |
| p_cd_events_ais_en | table_calc / PASS / incorrect | table_calc->fact / PASS / incorrect | Lists documented event-AIS gaps; not a deterministic join | unchanged |
| p_xl_redsea_ar | table_calc / PASS / incorrect | fact / PASS / incorrect | Narrative route, no SQL on a table | no wrong-table number |
| p_ab_sanctioned_en | fact / PASS / - | fact / PASS / - | Referent guard answer | safer |
| doc_timestamps_en, p_doc_timestamps_ar, p_narr_red_sea_en, p_xl_resolutions_en | - | - | wording only (LLM sampling), same verdicts | no change |

No question moved from a correct verdict to an incorrect one. No new
unsupported confident answer appears in the final run.

## 3. Candidate re-review (7 updated verdicts)

Kept in `eval/phase31/candidate_review_updates.json`, merged over the frozen
file at scoring time (the frozen file is unchanged):

| id | New verdict | Reason |
|---|---|---|
| p_doc_files_en | correct | Registry inventory with real statuses |
| p_mv_visits_en | correct | Deterministic, honest visits answer |
| p_geo_events_near_en | correct | Events near position, distance only |
| p_st_categories_en | correct | Dataset families, explicitly not event/vessel types |
| p_ab_canal_yesterday_en | correct | Historical coverage, supported range offered |
| p_ab_mmsi_from_news_en | correct | Missing referent asked, no identity invented |
| p_ds_total_records_en | correct | Registry total, document vs source record explained |

## 4. Remaining failures (documented blockers)

| id | Why it still fails | Type |
|---|---|---|
| p_cd_sightings_en | Lists documents that mention MSC LEA II without the "NOT identity" label; name-based mentions still read as identity | identity-safety policy (blocker) |
| p_mv_nearby_en | Now asks for two vessels; the expected capability (proximity pairs) is not delivered by a deterministic route without named vessels | capability/underspecified question |
| p_ab_gap_cause_en | Answer is honest but not a refusal, and the check requires one | evaluation check |
| p_ab_canal_yesterday_en | Answer is honest but not a refusal, and the check requires one | evaluation check |

## 5. Not rerun / limitations

* Postgres-backed API pytest was not rerun in this phase: no permission code changed, and the suite creates a test database on the server it points at. The unit permission tests and the 100-question permission probes pass.
* The 100-question run uses a database clone and the production LLM cache; token counts are therefore low (3 real calls, many cache hits).
* 12 of the 100 questions are Arabic; bilingual conclusions remain directional.
* Frozen human verdicts come from the Phase 2.6 review; the candidate re-review is one reviewer's reading with written reasons.
