# SSB Phase 2 - readiness report

Development and validation phase after the pilot. No full ingestion, no
deployment, no persistent-data change. Companion documents:
`SSB_PHASE2_EVALUATION_REPORT.md`, `SSB_PHASE2_TECHNICAL_CHANGES.md`,
`SSB_PHASE2_LIMITATIONS.md`, `SSB_PHASE2_ROLLBACK.md`.

## 1. Work completed

* Plausibility/language support corrected for Cyrillic (Russian, Ukrainian)
  and Persian, with the Arabic article heuristic restricted to Arabic prose and
  Markdown code spans excluded from the noise measure (D-058).
* Dataset discovery answered deterministically from the document registry, in
  Arabic and English, including vessel-filtered views (D-059).
* Movement-history recognition broadened (English and Arabic phrasings,
  relative periods) and ambiguity-aware vessel resolution (asks for
  clarification instead of guessing).
* Corpus-wide vessel statistics implemented deterministically (tracked
  vessels, top/fewest fixes, distribution, recent/stale positions,
  earliest/latest, largest gaps, distinct MMSI/IMO) (D-060).
* Geographic (bounding box, radius), proximity (time AND distance) and
  cross-dataset (exact identifier + time-window annotation) intents wired into
  the actual question layer through the existing routes (D-060).
* Invalid coordinates and named maritime areas without documented geometry
  produce explicit limitations instead of invented answers.
* Development evaluation set expanded from 10 to 22 public questions; the
  sealed 25 % was not touched.
* Existing-source regression and the Phase C/D readiness sets re-run.

## 2. Readiness criteria

| Area | Result | Evidence |
|---|---|---|
| Dataset discovery | **PASS** | `ds_vessel_en`, `ds_ar`, `doc_datasets_en` pass; inventory computed from the registry (`_dataset_answer` tests) |
| Vessel identification | **PASS** | `vessel_identity_en`, `ambiguous_vessel_en`; `resolve_vessel`/`_find_vessel` tests (MMSI, IMO, exact name, ambiguous) |
| Movement history | **PASS** | `vessel_history_dec_en`, `movement_variant_en`, `vessel_gaps_en`, `vessel_history_november_en` (coverage statement, no route) |
| Vessel statistics | **PASS** | `stats_tracked_en`, `stats_dist_en`, `stats_gaps_en`; `vessel_aggregates`/`rank_vessels` unit-tested |
| Geographic queries | **PASS** | `geo_radius_en`, `geo_invalid_en`, `geo_boundary_en` through the real pipeline |
| Proximity queries | **PASS** | `proximity_en` (30 min AND 2 km, labelled possible association) |
| Cross-dataset queries | **PARTIAL** | exact-identifier vessel-event join with time-window counts (`cross_events_en`); name-based joins for sightings/news remain possible associations only |
| Arabic support | **PASS** | `ds_ar`, `vessel_count_ar`, Arabic formatting tests |
| English support | **PASS** | 20 English items pass |
| Cross-language retrieval | **PASS** | Arabic question -> English source value; existing cross-lingual regression items |
| Plausibility validation | **PASS** | `test_quality_scripts.py` + 28 existing quality tests; 51/55 flagged units accepted, 4 correctly rejected |
| Citations | **PASS** | every deterministic answer carries `[n]` and the dataset name; evidence checks in the eval |
| Abstention | **PASS** | unknown MMSI, sparse November, invalid coordinates, undocumented boundary; abstention set 12/12 |
| Existing corpus regression | **PASS** | 24-question set 22/24 (baseline 21/24), abstention 12/12, completeness 12/13 |
| Permissions | **PASS** | `chat_user` sees SSB; no roles and unknown role see no table and no point; needs_review probe still excludes TARANIS |
| Concurrency | **PARTIAL** | two concurrent CLI requests both served (pipeline 8.6 s / 25.1 s); server-side isolation under authenticated concurrent HTTP requests was not exercised |
| Sealed SSB evaluation | **NOT TESTED** (by design) | sealed set untouched this phase |

No row is a hidden PASS: cross-dataset, concurrency and the sealed set are
explicitly partial/not tested. The one failing test in the full suite is the
known pre-existing parsing/corpus environment failure
(`eval/tests/test_parse_corpus.py::test_every_text_fact_extracted`), identical
to the Phase C/D baseline; the skips are the Postgres/Qdrant integration tests
(services not reachable from the test environment).

## 3. Test results

| Suite | Result |
|---|---|
| Full backend + eval suite | **417 passed, 51 skipped, 1 failed** |
| SSB/quality/repair group | 42 passed |
| Development SSB evaluation | 22/22 |
| Existing-source regression | 22/24 |
| Abstention / completeness | 12/12 and 12/13 |

## 4. Outstanding limitations

See `SSB_PHASE2_LIMITATIONS.md`: no documented geometry for named seas, no
Hebrew support, cross-dataset joins limited to exact identifiers, pilot-scale
corpus (1,000 records), and the full ingestion still gated.

## 5. Recommendation

The integration is materially more capable and has not regressed any existing
source. The remaining pilot-scale limitations are documented, not hidden. The
next step is the full sample ingestion (`GO FULL`) after the remaining
`needs_review`/re-processing decision, followed by a sealed final validation
and, separately, `DEPLOY`.

**Not started:** full ingestion, deployment, live synchronization - waiting for
explicit authorization.
