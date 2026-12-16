# SSB Phase 2 - evaluation report

Development evaluation of the SSB integration through the real application
pipeline (`chat_user` role, production model and retrieval settings). Sealed
items were **not** run or inspected in this phase.

## 1. Development evaluation set

`eval/ssb/questions.jsonl` - 22 public questions (the 25 % sealed subset stays
in `eval/ssb/sealed.jsonl`, untouched). Expected values for numerical items were
computed independently from the source data (`fixes.csv`, `documents.jsonl`),
never written by the LLM.

| id | lang | category | route | seconds | result |
|---|---|---|---|---|---|
| doc_datasets_en | en | documentation | metadata | 0.02 | PASS |
| doc_timestamps_en | en | documentation | compare | 12.25 | PASS |
| ds_vessel_en | en | dataset_discovery | metadata | 0.01 | PASS |
| ds_ar | ar | dataset_discovery | metadata | 0.01 | PASS |
| vessel_identity_en | en | vessel_identity | table_calc | 11.48 | PASS (evidence check corrected) |
| ambiguous_vessel_en | en | vessel_identity | table_calc | 0.15 | PASS |
| vessel_fix_count_en | en | vessel_stats | table_calc | 0.51 | PASS |
| stats_tracked_en | en | vessel_stats | table_calc | 0.36 | PASS |
| stats_dist_en | en | vessel_stats | table_calc | 0.15 | PASS |
| stats_gaps_en | en | vessel_stats | table_calc | 0.26 | PASS |
| vessel_history_dec_en | en | vessel_movement | table_calc | 0.29 | PASS |
| movement_variant_en | en | vessel_movement | table_calc | 0.41 | PASS |
| vessel_gaps_en | en | vessel_movement | table_calc | 0.48 | PASS |
| vessel_history_november_en | en | abstention | table_calc | 0.39 | PASS |
| vessel_unknown_abstain_en | en | abstention | table_calc->fact | 26.34 | PASS |
| vessel_count_ar | ar | cross_language | table_calc | 0.15 | PASS |
| geo_radius_en | en | geographic | table_calc | 0.32 | PASS |
| geo_invalid_en | en | geographic | table_calc | 0.44 | PASS |
| geo_boundary_en | en | geographic | table_calc | 0.38 | PASS |
| proximity_en | en | proximity | compare | 1.09 | PASS |
| cross_events_en | en | cross_dataset | table_calc | 0.66 | PASS |
| ais_gap_events_en | en | statistical | table_calc | 0.62 | PASS |

**Result: 22/22 pass** with the final code (the identity item's source check was
corrected to accept the vessels report as well as the tracked-vessels table -
the answer and its citation were already correct).

Latency: most SSB structured questions answer in 0.1-1.1 s (deterministic
layer); the two that go through full generation took 12-26 s.

## 2. Arabic / English / cross-language

* Arabic dataset discovery (`ds_ar`) - Arabic answer, PASS.
* Arabic fix count for a vessel (`vessel_count_ar`) - Arabic answer with the
  English source value, PASS.
* English question over Arabic evidence and Arabic question over English
  evidence are exercised by the 24-question regression set (Houthi report,
  NSPO) and by the smoke questions; the SSB Arabic report text was verified in
  the database (Arabic preserved in DOCX ingestion).
* Identifiers (MMSI/IMO) are never translated.

## 3. Existing-source regression

| Set | Baseline | Phase 2 final |
|---|---|---|
| Live 24-question set | 20/24 (1.0.6), 21/24 (Phase D) | **22/24** |
| Abstention (12) | 11/12 (Phase C/D) | **12/12** |
| Completeness (13) | 11/13 (Phase C/D) | **12/13** |

No regression: every set is equal or better than the Phase C/D baseline. The
remaining failures are pre-existing: `C09_udhr_article23_en` (wrong article
selected) and `vat_construction_crude_ar`, `rsf_total` in the 24-question set
(all also fail on 1.0.6). The 24-question set improved by one item and the
abstention set is now perfect; the completeness set improved from 11/13 to
12/13 (C13 now passes).

## 4. Structured AIS and geographic accuracy

Expected values were computed independently from `fixes.csv` with plain Python
(counts per MMSI, haversine over the ordered rows): SEAPEAK CREOLE 1,102 fixes;
MSC LEA II 4,869 fixes; track distance 1,921.665 km; per-vessel distribution
min 1 / median 51.0 / max 4,869; one AIS fix within 5 km of 31.9, 34.4. The
system returned exactly these values.

## 5. Citation and abstention

* Every deterministic answer carries a `[n]` citation to the underlying table
  or record and names the dataset used.
* Abstention cases: unknown MMSI (refused), November movement (states the
  coverage instead of a route), invalid coordinates (explicit message),
  undocumented sea boundary (explicit message).

## 6. Permissions and concurrency

* Permissions: `chat_user` sees the SSB tables and points; **no roles** and an
  **unknown role** see no table and no SSB point (`load_ssb_tables` returns
  empty, `compute` returns nothing); the vector probe for an unknown role
  returns nothing. The `needs_review` probe still excludes TARANIS.
* Concurrency: see the readiness report (one- and two-user runs).

## 7. Failures found and fixed during this phase

| Failure | Root cause | Fix |
|---|---|---|
| dataset question incomplete | answer synthesised from vector/metadata context | registry-based deterministic inventory |
| movement variants not recognised | intent regex missed "where was", "positions", Arabic "تحركات" | broader bilingual intents |
| statistics not deterministic | intents not wired to aggregates | `vessel_aggregates` + `_stats_answer` |
| geo/proximity/cross not reached | route hints and hooks missing on `compare`/`metadata`; plural "vessels" not matched | `_SSB_QUESTION`/`_SSB_INTENT` broadened, `_compare` hook added |
| named area answered from data | no geometry check | explicit limitation answer |
| invalid coordinates ignored | no validation | explicit validation answer |
| ambiguous vessel resolved silently | exact-name only matching | partial-name matching that asks when several match |
| RUS/UKR/FA records rejected | Arabic/English-only plausibility | supported-script correction (D-058) |

## 8. Remaining limitations

See `docs/SSB_PHASE2_LIMITATIONS.md`.
