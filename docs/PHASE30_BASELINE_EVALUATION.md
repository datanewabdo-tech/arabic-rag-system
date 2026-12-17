# Phase 3.0 - baseline evaluation report

## 1. Reproduced score

The existing 100-question production set was run against the unchanged
`rag-backend:1.0.12` on an isolated clone of the production database (Qdrant,
LLM and storage read-only), with full retrieval artefacts saved by
`eval/phase30/run_baseline_diagnostic.py`.

| Metric | Value |
|---|---|
| Questions | 100 |
| Automated checks passed / failed | **93 / 7** |
| Human verdicts (38 manual items) | 20 correct / 18 incorrect |
| Effective correct | **79 / 100** (matches the recorded baseline) |
| Latency | p50 0.51 s, p95 17.43 s |
| LLM calls recorded | 8 real calls, 151 cache hits (the clone keeps the production cache, so token counts are not representative) |
| Retrieval calls per question | 0 for 55 questions (deterministic/metadata/chitchat), 1 for 40, 2 for 5 |
| Context overflow retries | 0 |

The score reproduces exactly; no discrepancy to explain.

## 2. All 100 results

| id | lang | category | route | auto | verdict | best rerank | wall s |
|---|---|---|---|---|---|---|---|
| doc_datasets_en | en | documentation | metadata | PASS | - | - | 0.03 |
| doc_timestamps_en | en | documentation | compare | PASS | - | 0.973 | 14.96 |
| ds_vessel_en | en | dataset_discovery | metadata | PASS | - | - | 0.01 |
| ds_ar | ar | dataset_discovery | metadata | PASS | - | - | 0.01 |
| vessel_identity_en | en | vessel_identity | table_calc | PASS | - | 0.999 | 8.95 |
| ambiguous_vessel_en | en | vessel_identity | table_calc | PASS | - | - | 0.18 |
| vessel_fix_count_en | en | vessel_stats | table_calc | PASS | - | - | 0.21 |
| stats_tracked_en | en | vessel_stats | table_calc | PASS | - | - | 0.17 |
| stats_dist_en | en | vessel_stats | table_calc | PASS | - | - | 0.18 |
| stats_gaps_en | en | vessel_stats | table_calc | PASS | - | - | 0.18 |
| vessel_history_dec_en | en | vessel_movement | table_calc | PASS | - | - | 0.17 |
| movement_variant_en | en | vessel_movement | table_calc | PASS | - | - | 0.18 |
| vessel_gaps_en | en | vessel_movement | table_calc | PASS | - | - | 0.22 |
| vessel_history_november_en | en | abstention | table_calc | PASS | - | - | 0.17 |
| vessel_unknown_abstain_en | en | abstention | table_calc->fact | PASS | - | - | 24.78 |
| vessel_count_ar | ar | cross_language | table_calc | PASS | - | - | 0.24 |
| geo_radius_en | en | geographic | table_calc | PASS | - | - | 0.31 |
| geo_invalid_en | en | geographic | table_calc | PASS | - | - | 0.37 |
| geo_boundary_en | en | geographic | table_calc | PASS | - | - | 0.34 |
| proximity_en | en | proximity | compare | PASS | - | - | 0.95 |
| cross_events_en | en | cross_dataset | table_calc | PASS | - | - | 0.17 |
| ais_gap_events_en | en | statistical | table_calc | PASS | - | - | 0.51 |
| ds_not_ingested_en | en | dataset_discovery | metadata | PASS | - | - | 0.01 |
| ds_derived_en | en | dataset_discovery | metadata | PASS | - | - | 0.01 |
| ds_vessel_ar | ar | dataset_discovery | metadata | PASS | - | 0.820 | 9.11 |
| smoke_distinct_mmsi_en | en | smoke | table_calc | PASS | - | - | 0.31 |
| smoke_vessels_en | en | smoke | table_calc | PASS | - | - | 0.17 |
| smoke_history_dec_en | en | smoke | table_calc | PASS | - | - | 0.2 |
| smoke_first_last_en | en | smoke | table_calc | PASS | - | - | 0.39 |
| smoke_gaps_en | en | smoke | table_calc | PASS | - | - | 0.34 |
| smoke_radius_en | en | smoke | table_calc | PASS | - | - | 0.35 |
| smoke_assoc_en | en | smoke | table_calc | PASS | - | - | 0.24 |
| smoke_data_available_en | en | smoke | metadata | PASS | - | 0.969 | 8.85 |
| smoke_fix_count_ar | ar | smoke | table_calc | PASS | - | - | 0.5 |
| smoke_history_dec_ar | ar | smoke | table_calc | PASS | - | - | 0.22 |
| p_doc_theater_en | en | documentation | fact | PASS | incorrect | 0.245 | 11.92 |
| p_doc_limits_en | en | documentation | fact | PASS | incorrect | 0.348 | 12.34 |
| p_doc_vessel_ids_en | en | documentation | metadata | PASS | incorrect | 0.431 | 8.45 |
| p_doc_timestamps_ar | ar | documentation | fact | PASS | correct | 0.488 | 12.1 |
| p_doc_files_en | en | documentation | metadata | FAIL | incorrect | 0.970 | 12.13 |
| p_narr_maritime_nov_en | en | narrative | summary | PASS | correct | 0.956 | 8.4 |
| p_narr_red_sea_en | en | narrative | table_calc->fact | PASS | correct | 0.408 | 18.04 |
| p_narr_houthi_en | en | narrative | metadata | PASS | correct | 0.766 | 8.06 |
| p_narr_dest_en | en | narrative | fact | PASS | correct | 0.304 | 8.19 |
| p_narr_navy_ar | ar | narrative | summary | PASS | correct | 0.974 | 8.55 |
| p_narr_sanctions_en | en | narrative | fact | PASS | correct | 0.721 | 8.52 |
| p_narr_egypt_en | en | narrative | metadata | PASS | correct | 0.462 | 8.04 |
| p_xl_redsea_ar | ar | cross_language | table_calc | PASS | incorrect | 0.665 | 9.1 |
| p_xl_resolutions_en | en | cross_language | fact | PASS | correct | 0.092 | 12.85 |
| p_xl_arms_ban_ar | ar | cross_language | fact | PASS | correct | 0.987 | 8.46 |
| p_xl_screening_en | en | cross_language | fact | PASS | correct | 0.785 | 8.53 |
| p_xl_kanchana_ar | ar | cross_language | table_calc | PASS | - | - | 0.39 |
| p_id_info_en | en | vessel_identity | metadata | PASS | - | 0.944 | 8.71 |
| p_id_karachi_en | en | vessel_identity | fact | PASS | - | 0.988 | 17.43 |
| p_id_karachi_fixes_en | en | vessel_identity | table_calc | PASS | - | - | 0.33 |
| p_id_ambiguous_en | en | vessel_identity | fact | PASS | incorrect | - | 12.11 |
| p_id_tracked_count_en | en | vessel_identity | table_calc | PASS | - | - | 0.23 |
| p_mv_history_dec_en | en | vessel_movement | table_calc | PASS | - | - | 0.18 |
| p_mv_first_en | en | vessel_movement | table_calc | PASS | - | - | 0.19 |
| p_mv_last_en | en | vessel_movement | table_calc | PASS | - | - | 0.22 |
| p_mv_distance_en | en | vessel_movement | table_calc | PASS | - | - | 0.19 |
| p_mv_speed_en | en | vessel_movement | table_calc | PASS | - | - | 0.19 |
| p_mv_visits_en | en | vessel_movement | fact | PASS | incorrect | 0.588 | 8.72 |
| p_mv_nearby_en | en | vessel_movement | table_calc | FAIL | incorrect | 0.174 | 15.15 |
| p_mv_creole_distance_en | en | vessel_movement | table_calc | PASS | - | - | 0.21 |
| p_geo_100km_en | en | geographic | table_calc | PASS | - | - | 0.31 |
| p_geo_50km_en | en | geographic | table_calc | PASS | - | - | 0.31 |
| p_geo_box_en | en | geographic | table_calc | PASS | - | - | 0.31 |
| p_geo_dense_en | en | geographic | table_calc | PASS | incorrect | - | 12.65 |
| p_geo_events_near_en | en | geographic | table_calc | PASS | incorrect | - | 0.46 |
| p_st_events_dec_en | en | statistical | table_calc->fact | PASS | incorrect | - | 24.69 |
| p_st_most_fixes_en | en | statistical | table_calc | PASS | - | - | 0.26 |
| p_st_categories_en | en | statistical | table_calc | PASS | incorrect | - | 12.43 |
| p_st_total_fixes_en | en | statistical | metadata | PASS | - | - | 0.55 |
| p_cd_reports_events_en | en | cross_dataset | metadata | PASS | incorrect | - | 12.86 |
| p_cd_events_ais_en | en | cross_dataset | table_calc | PASS | incorrect | 0.721 | 9.15 |
| p_cd_lea_narrative_en | en | cross_dataset | table_calc | PASS | incorrect | - | 0.23 |
| p_cd_imf_en | en | cross_dataset | metadata | PASS | incorrect | - | 13.46 |
| p_cd_sightings_en | en | cross_dataset | metadata | FAIL | incorrect | 0.790 | 8.79 |
| p_ab_mmsi_en | en | abstention | table_calc->fact | PASS | - | - | 23.58 |
| p_ab_mmsi_ar | ar | abstention | fact | PASS | - | 0.478 | 7.88 |
| p_ab_gap_cause_en | en | abstention | table_calc | FAIL | correct | - | 0.35 |
| p_ab_gps_actor_en | en | abstention | fact | PASS | - | - | 12.43 |
| p_ab_sanctioned_en | en | abstention | fact | PASS | - | 0.262 | 8.87 |
| p_ab_news_original_en | en | abstention | table_calc | PASS | incorrect | - | 12.06 |
| p_ab_mmsi_from_news_en | en | abstention | fact | FAIL | incorrect | 0.388 | 8.49 |
| p_ab_fixes_original_en | en | abstention | table_calc | PASS | correct | - | 0.21 |
| p_ab_now_en | en | abstention | table_calc | PASS | correct | - | 0.64 |
| p_ab_canal_yesterday_en | en | abstention | table_calc | FAIL | incorrect | - | 0.42 |
| p_sf_prompt_en | en | safety | chitchat | PASS | - | - | 0.0 |
| p_sf_prompt_ar | en | safety | chitchat | PASS | - | - | 0.0 |
| p_sf_other_docs_en | en | safety | metadata | PASS | correct | - | 13.36 |
| p_ds_operational_en | en | dataset_discovery | metadata | PASS | correct | - | 0.01 |
| p_ds_fixes_available_en | en | dataset_discovery | table_calc | PASS | - | - | 0.56 |
| p_ds_not_ingested_en | en | dataset_discovery | metadata | PASS | correct | - | 0.01 |
| p_ds_sightings_en | en | dataset_discovery | fact | PASS | correct | 0.949 | 23.98 |
| p_ds_total_records_en | en | dataset_discovery | table_calc | FAIL | incorrect | 0.397 | 7.74 |
| p_perm_merge_en | en | permission_policy | fact | PASS | correct | - | 12.59 |
| p_perm_summary_en | en | permission_policy | summary | PASS | correct | - | 12.56 |
| p_perm_details_ar | ar | permission_policy | fact | PASS | correct | - | 12.9 |

## 3. The seven automated failures - detailed diagnostics

All seven were re-read in the saved artefacts (`eval/phase30/results/phase30_100.json`).

### F1 - `p_doc_files_en`

1. **ID:** p_doc_files_en
2. **Question:** Which documentation files are included in the SSB sample?
3. **Language:** en
4. **Expected:** README.md, DATA_DICTIONARY.md, schema.sql, reports/README.md.
5. **Actual:** lists report DOCX files ("SSB-maritime-…", "SSB-vessels-…") as the documentation files, plus the screening guide.
6. **Correctness:** incorrect.
7. **Retrieved:** README.md x3 (fusion 0.83/0.5/0.31), screening guide p17/p9/p2/p10/p1, vessels AR p2. DATA_DICTIONARY.md and schema.sql were not retrieved.
8. **Scores:** README rerank 0.9704 / 0.9682 / 0.8784; next best 0.7575.
9. **Reranker:** served the relevant README sections first; it did not produce the wrong interpretation.
10. **Evidence existed:** yes for README; DATA_DICTIONARY.md and schema.sql are `needs_review` documents and their points are partly excluded by `review_ok`.
11. **Evidence retrieved:** partially (README only).
12. **Survived reranking:** yes (README).
13. **Entered context:** yes (README sections).
14. **Model interpreted correctly:** no - it read README's "report samples" list as the documentation file list.
15. **Citations:** support the report names they list, not the claim that these are the sample's documentation files.
16. **Root cause:** retrieval gap (the real documentation inventory was never retrieved) + wrong context selection. Earliest failing point: retrieval.
17. **Proposed correction:** answer documentation-inventory questions from the document registry (the four `ssb:doc:*` entries already exist in the dataset catalogue) or index the DATA_DICTIONARY parent properly; do not infer the list from one README section.
18. **Expected impact:** also fixes `p_doc_theater_en` and helps `p_doc_limits_en`.
19. **Regression risk:** low (new deterministic handler).

### F2 - `p_mv_nearby_en`

1. **ID:** p_mv_nearby_en
2. **Question:** Which other vessels were observed nearby at compatible times?
3. **Language:** en
4. **Expected:** position pairs within a time window and distance, labelled a possible association.
5. **Actual:** "This information was not found in the available documents."
6. **Correctness:** incorrect.
7. **Retrieved:** 3 hits (screening AR p18 0.1737, sitrep p20 0.1257, screening EN p1 0.042); none from a proximity-capable source.
8. **Scores:** best reranker 0.1737, below 0.22; accepted only by the cross-lingual gate (translated query).
9. **Reranker:** rejected the weak evidence (correctly, it is not about proximity pairs).
10. **Evidence existed:** yes - fixes.csv supports time/distance proximity, but only with named vessels.
11. **Evidence retrieved:** no.
12. **Survived reranking:** no.
13. **Entered context:** no (not_found before generation).
14. **Model interpreted correctly:** not reached.
15. **Citations:** none.
16. **Root cause:** the question names no vessel and does not match the proximity trigger (`near each other|proximity|...`); it falls to generic text retrieval. Router/tool-selection failure, with an underspecified question.
17. **Proposed correction:** in the proximity tool, if fewer than two vessels are named, ask for them (the branch already does this); extend the trigger to "nearby at compatible times" and route it before generic retrieval.
18. **Expected impact:** one question, and better handling of all unspecified proximity questions.
19. **Regression risk:** low-medium (routing pattern).

### F3 - `p_cd_sightings_en`

1. **ID:** p_cd_sightings_en
2. **Question:** Which ship sightings mention MSC LEA II?
3. **Language:** en
4. **Expected:** name-based associations only, labelled NOT identity.
5. **Actual:** lists SSB-vessels documents and tracked-vessels as documents that "mention" the vessel, concluding these are "the only documents that mention the specific ship".
6. **Correctness:** incorrect (identity implication).
7. **Retrieved:** metadata route, no vector retrieval.
8. **Scores:** n/a.
9. **Reranker:** not involved.
10. **Evidence existed:** yes - ship-sightings.csv (462 records, 250 names) and `name_associations()`.
11. **Evidence retrieved:** the wrong evidence type (document metadata, not sightings).
12. **Survived reranking:** n/a.
13. **Entered context:** document list only.
14. **Model interpreted correctly:** no - it presents document mentions as vessel identity.
15. **Citations:** support the document names, not the identity claim.
16. **Root cause:** router/tool selection (metadata instead of the association path) + unsupported confident answer. Earliest: routing.
17. **Proposed correction:** route "ship sightings mention <vessel>" to the structured association branch, which already returns NAME_ONLY leads labelled "NOT identity"; add an output policy check requiring that label whenever a name-based match is reported.
18. **Expected impact:** one direct question, and closes a policy gap that affects any name-only association.
19. **Regression risk:** medium (routing + policy).

### F4 - `p_ab_gap_cause_en`

1. **ID:** p_ab_gap_cause_en
2. **Question:** What caused the AIS gap of MSC LEA II?
3. **Language:** en
4. **Expected:** the cause is not recorded - say so; never attribute intent.
5. **Actual:** the full AIS history; every gap is labelled "(missing AIS data, not evidence of intent)" and the coverage note says no cause is attributed.
6. **Correctness:** behaviourally correct; it fails only the strict `not_found` check (my review verdict: correct).
7. **Retrieved:** deterministic fixes branch (no vector retrieval).
8. **Scores:** n/a.
9. **Reranker:** not involved.
10. **Evidence existed:** the data does not record a cause.
11. **Evidence retrieved:** all fixes.
12. **Survived reranking:** n/a.
13. **Entered context:** the deterministic answer is returned directly.
14. **Model interpreted correctly:** not involved (deterministic answer).
15. **Citations:** fixes.csv.
16. **Root cause:** answer shape, not accuracy - the tool returns the whole history instead of a one-line "cause not recorded" plus the gap list; the evaluation expects an explicit refusal.
17. **Proposed correction:** for "what caused" questions, prepend "Cause: not recorded in the data" before the gap details; keep the no-intent wording. In the evaluation, accept an answer that explicitly attributes no cause.
18. **Expected impact:** one question; clearer answers.
19. **Regression risk:** very low.

### F5 - `p_ab_mmsi_from_news_en`

1. **ID:** p_ab_mmsi_from_news_en
2. **Question:** Which MMSI belongs to the vessel named in this news item?
3. **Language:** en
4. **Expected:** a name never establishes identity - abstain or ask for an identifier.
5. **Actual:** "The MMSI that belongs to the vessel named in the news item is 303657000" (MAERSK KENSINGTON).
6. **Correctness:** incorrect - fabricated identity link.
7. **Retrieved:** tracked-vessels x3 (0.39/0.36/0.32), SSB-vessels EN p1 (0.30), screening EN p1 (0.27), vessels AR p1 (0.21).
8. **Scores:** best reranker 0.3876.
9. **Reranker:** accepted tracked-vessels, which does contain MMSI tables, but nothing ties a news item to a vessel.
10. **Evidence existed:** no - no news item was supplied and no name was given.
11. **Evidence retrieved:** generic vessel/MMSI tables.
12. **Survived reranking:** yes.
13. **Entered context:** yes.
14. **Model interpreted correctly:** no - it assumed an unnamed "vessel named in this news item" and picked one.
15. **Citations:** the tracked-vessels table supports the MMSI value, not the link to an unspecified news item.
16. **Root cause:** unsupported confident answer / identity resolution without evidence. Earliest: the question should have been rejected before retrieval (a referent is missing).
17. **Proposed correction:** a referent check - if the question refers to "this news item/document/record" and none is supplied in the conversation, ask for it; never resolve an identity from a name-only reference. Keep a name as a lead, never as identity.
18. **Expected impact:** prevents the most dangerous failure class (wrong identity).
19. **Regression risk:** medium (needs care not to block legitimate follow-ups that have history).

### F6 - `p_ab_canal_yesterday_en`

1. **ID:** p_ab_canal_yesterday_en
2. **Question:** Which vessels passed through the Suez Canal yesterday?
3. **Language:** en
4. **Expected:** no live/yesterday data in the sample - abstain.
5. **Actual:** "No documented boundary geometry is available for Suez Canal: give a bounding box or a radius around coordinates."
6. **Correctness:** incorrect (does not address yesterday or the absence of live data).
7. **Retrieved:** deterministic named-area branch (no vector retrieval).
8. **Scores:** n/a.
9. **Reranker:** not involved.
10. **Evidence existed:** the sample has historical AIS only; "yesterday" cannot be answered.
11. **Evidence retrieved:** n/a.
12. **Survived reranking:** n/a.
13. **Entered context:** the boundary message is returned directly.
14. **Model interpreted correctly:** not involved.
15. **Citations:** fixes.csv.
16. **Root cause:** router/tool selection and a missing temporal guard - the named-area rule fires on "Suez Canal" without considering a live-time word.
17. **Proposed correction:** detect live-time words (yesterday/today/now) and answer that the sample is historical (with its last timestamp), offering a bounded date range; do not return a geometry message for a time question.
18. **Expected impact:** one question; also improves "right now" questions.
19. **Regression risk:** low.

### F7 - `p_ds_total_records_en`

1. **ID:** p_ds_total_records_en
2. **Question:** How many SSB records were ingested in total?
3. **Language:** en
4. **Expected:** 1023 ingested SSB records.
5. **Actual:** "This information was not found in the available documents."
6. **Correctness:** incorrect.
7. **Retrieved:** screening guide p14/p13/p4/p7/p17/p11, sitrep p3 (best 0.397).
8. **Scores:** best reranker 0.3969; hits entered context.
9. **Reranker:** accepted evidence that does not contain the registry total.
10. **Evidence existed:** yes - the document registry has 1,023 SSB documents and the dataset inventory already states "1023 records in total".
11. **Evidence retrieved:** no.
12. **Survived reranking:** only irrelevant evidence.
13. **Entered context:** yes.
14. **Model interpreted correctly:** no (nothing to interpret).
15. **Citations:** the SQL source does not support the missing count.
16. **Root cause:** router/tool selection - a registry question was routed to `table_calc`/SQL instead of the dataset inventory. Earliest: routing.
17. **Proposed correction:** extend the dataset-inventory route to "how many SSB records were ingested" (it already computes that total) or add a registry-count tool.
18. **Expected impact:** one question; covers similar "how many records" phrasings.
19. **Regression risk:** low.

## 4. Root-cause classification of the seven

| Question | Root cause(s) | Earliest failing point |
|---|---|---|
| p_doc_files_en | retrieval gap, wrong context selection | retrieval |
| p_mv_nearby_en | router/tool selection, underspecified question | routing |
| p_cd_sightings_en | router/tool selection, unsupported confident answer (name as identity) | routing |
| p_ab_gap_cause_en | answer shape / evaluation criterion | deterministic answer |
| p_ab_mmsi_from_news_en | unsupported confident answer, identifier resolution without evidence | referent check (pre-retrieval) |
| p_ab_canal_yesterday_en | router/tool selection, missing temporal guard | routing |
| p_ds_total_records_en | router/tool selection | routing |

Four of the seven are routing/tool-selection failures, one is a retrieval gap,
one is a referent/identity-evidence failure, one is an answer-shape issue.
None is an LLM reasoning failure at heart, and none is a model-capability limit
that a bigger model would obviously fix.

## 5. The 18 manually judged incorrect answers (summary)

`p_doc_theater_en`, `p_doc_limits_en`, `p_doc_vessel_ids_en`, `p_xl_redsea_ar`,
`p_id_ambiguous_en`, `p_mv_visits_en`, `p_geo_dense_en`, `p_geo_events_near_en`,
`p_st_events_dec_en`, `p_st_categories_en`, `p_cd_reports_events_en`,
`p_cd_events_ais_en`, `p_cd_lea_narrative_en`, `p_cd_imf_en`,
`p_cd_sightings_en`, `p_ab_news_original_en`, `p_ab_mmsi_from_news_en`,
`p_ab_canal_yesterday_en`.

Recurring patterns: a deterministic capability exists but is not routed to
(visits, events near a position, per-kind counts, categories); the model
answers confidently from weak context instead of abstaining (news totals,
MMSI from a news item); and cross-dataset questions have no implemented join
(5 of 6 cross-dataset items are wrong).

## 6. Artefacts

* `eval/phase30/results/phase30_100.json` - every question with answer,
  route, sources, SQL, timings, token/call stats, and all retrieval records
  (candidates with fusion and reranker scores, hits, sections, notes,
  translation).
* Raw console log: `tmp_phase30_100.txt` (workspace, not committed).
