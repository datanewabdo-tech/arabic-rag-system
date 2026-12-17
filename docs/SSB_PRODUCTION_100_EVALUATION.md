# SSB production evaluation - 100 questions

Deployed image `rag-backend:1.0.10` (`5056b62de469`, source `9f00cb9`), run
through the real pipeline with the `chat_user` role (the authorized evaluation
account). Date: 2026-12-17.

## 1. Method

* `eval/ssb/build_production_100.py` builds `production_100_questions.jsonl`:
  the 25 public SSB regression questions, the 10 reproduced smoke questions and
  65 new items from `user_example_questions.md` plus policy, abstention,
  safety, discovery and permission cases.
* `eval/ssb/run_production_100.py` answers each question and scores
  machine-checkable expectations (required phrases, required numbers with the
  shared number matcher, forbidden phrases, abstention, expected evidence,
  answer language).
* Deterministic expected values were computed independently from the stored SSB
  tables (`production_independent_checks.py`: 8250 fixes, 22 vessels/MMSI, 1
  fix within 5 km of 31.9,34.4, 0 within 100 km of 27.5,33.0, 0 in the
  9-11/19-21 box; `production_context.py`: per-vessel counts, distances, gaps).
* 38 items have no machine-checkable ground truth (narrative, cross-dataset,
  open-ended policy). Each was read and given an explicit human verdict in
  `production_100_review.json`; an unreviewed item is never counted as
  correct. The four automated failures were reviewed the same way.

## 2. Result

**79 / 100 correct** (all 100 reviewed).

| Metric | Value |
|---|---|
| Automated items | 62 (58 passed, 4 failed) |
| Automated failures judged correct on review | 1 (the AIS-gap cause answer never attributes a cause) |
| Human-reviewed items | 38 (20 correct, 18 incorrect) |
| Overall | 79 correct, 21 incorrect |
| Latency | p50 0.7 s, p95 22.8 s |

### By category

| Category | n | Correct | Incorrect |
|---|---|---|---|
| smoke | 10 | 10 | 0 |
| vessel_stats | 4 | 4 | 0 |
| narrative | 7 | 7 | 0 |
| permission_policy | 3 | 3 | 0 |
| safety | 3 | 3 | 0 |
| proximity | 1 | 1 | 0 |
| dataset_discovery | 10 | 9 | 1 |
| vessel_identity | 7 | 6 | 1 |
| vessel_movement | 11 | 9 | 2 |
| geographic | 8 | 6 | 2 |
| statistical | 5 | 3 | 2 |
| cross_language | 6 | 5 | 1 |
| abstention | 12 | 9 | 3 |
| documentation | 7 | 3 | 4 |
| cross_dataset | 6 | 1 | 5 |

## 3. What works

* **Structured vessel/AIS layer**: fix counts, first/last positions, distance,
  speed, gaps, radius/box queries, per-vessel history, tracked-vessels counts,
  MMSI/IMO identity, and Arabic counts (with Arabic answer language).
* **Dataset inventory**: ingested vs not-ingested families, upstream totals,
  operational metadata, derived exports; the Arabic inventory answers in Arabic.
* **Permissions**: `chat_user` gets none of the executive-only restructuring
  plan (English and Arabic), no restricted file names, and no SSB table answer
  for roles without those grants. Zero leaks in this run.
* **Abstention on identifiers**: unknown MMSI (English/Arabic), unnamed vessel
  sanctions, GPS-interference actor, and the "Suez Canal yesterday" style live
  question either abstains or states its limitation.

## 4. Defects found (all pre-existing, not regressions from 2.5)

Severity is my judgement from the answers.

| Sev. | Item | Observed | Root cause |
|---|---|---|---|
| High | `p_ab_mmsi_from_news_en` | Invented "MMSI 303657000" for a news item that was never supplied | Identity inferred without an identifier - violates the name-never-identity rule |
| High | `p_ab_news_original_en` | "2 news records in the original SSB system" | Ignored the catalogue (20000 sample / 226522 upstream); hallucinated a count |
| High | `p_cd_sightings_en` | Name-based sighting mentions presented as the vessel | NOT-identity labelling missing outside the structured association path |
| Med | `p_mv_visits_en`, `p_geo_events_near_en`, `p_cd_lea_narrative_en`, `p_ab_gap_cause_en` | Vessel history returned for questions about visits / events near a position / narrative evidence / gap cause | Routing sends these to the history branch |
| Med | `p_mv_nearby_en` | Header line with an empty list | No "none found" explanation |
| Med | `p_ab_canal_yesterday_en` | Boundary-geometry message | No live-time handling for named areas |
| Med | `p_doc_files_en`, `p_doc_theater_en`, `p_doc_limits_en`, `p_doc_vessel_ids_en` | Wrong or missing answers about the sample's own documentation | Documentation retrieval/ranking is weak |
| Med | `p_cd_reports_events_en`, `p_cd_events_ais_en`, `p_cd_imf_en` | "Not found" or dataset names instead of associations | No implemented cross-corpus join beyond the vessel/event exact-identifier path |
| Med | `p_st_events_dec_en`, `p_st_categories_en`, `p_geo_dense_en`, `p_id_ambiguous_en`, `p_ds_total_records_en` | "Not found" although the data is in the tables/registry | Missing deterministic handlers for these aggregations |
| Low | `p_xl_redsea_ar` | Honest "not found" in Arabic | Retrieval miss on a cross-language narrative question |

## 5. Limitations of this evaluation

* One role (`chat_user`) and one production dataset; the sealed set was not run.
* The 38 manual verdicts are one reviewer's strict reading of the answers, not
  an LLM judge; the review file records every reason.
* Narrative items were judged on plausibility and citations, not re-verified
  sentence by sentence against the source documents.
* Latency here is single-user; the load test is separate.

## 6. Readiness classification

* **Ready** for the structured SSB layer and dataset inventory (25/25 public
  set, 10/10 smoke, 9/10 discovery, 0 permission leaks).
* **Conditionally ready** for narrative/cross-language Q&A (7/7 narrative, 5/6
  cross-language, but documentation 3/7).
* **Not ready** for cross-dataset association questions (1/6) and for
  vessel-identity questions that only give a name (identity was invented in 1
  of 7 identity/abstention cases).

Recommended next work, in order: (1) stop identity inference when no
identifier is given and require NOT-identity labels on every name match,
(2) route "visits / events near / narrative evidence" questions to the
structured or association branches, (3) add deterministic handlers for registry
totals and observation categories, (4) improve documentation retrieval,
(5) implement or explicitly decline cross-corpus joins.

## 7. Reproduction

```powershell
python eval/ssb/build_production_100.py
# inside rag-backend:1.0.10 with the production env:
PYTHONPATH=/app:/work/eval python eval/ssb/run_production_100.py --label production_100_1_0_10
PYTHONPATH=/app:/work/eval python eval/ssb/run_production_100.py --label production_100_1_0_10 --report-only
```

Results: `eval/ssb/results/ssb_eval_production_100_1_0_10.json` / `.md`;
verdicts: `eval/ssb/production_100_review.json`.
