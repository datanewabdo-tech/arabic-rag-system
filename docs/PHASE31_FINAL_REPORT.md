# Phase 3.1 - final report

**Decision: CONDITIONAL PASS** - the candidate is a clear, measured improvement
with no regressions, but it has documented blockers (identity labelling for
name-based sightings) and two evaluation-check mismatches. It is **not**
deployment-authorized.

## 1. Executive summary

Phase 3.1 repaired the deterministic routing gaps diagnosed in Phase 3.0 and
added identity/referent, table-selection, temporal and answer-shape guards, all
inside the existing architecture (no new database, model, planner or agent).
On the frozen 100-question set the automated checks went from 93/100 to 96/100
with **zero new failures**; seven answers were independently re-reviewed as
correct (frozen-verdict score 79 -> candidate re-review 86). The 25-question
public set (25/25), the 36-question vessel inventory (36/36) and the NSPO
answer (62, page 100) are unchanged, and the backend suite is 505 passed.

## 2. Exact implementation changes

* New deterministic SSB routes in `app/ssb/query.py`: documentation inventory,
  registry totals, per-kind event counts, events near a position, live-time
  guard, AIS-gap cause first, vessel visits, observation-category counts.
* One grouped ordered regex block instead of scattered additions; handlers keep
  the existing `SsbResult` provenance.
- `app/generation/pipeline.py`: referent guard before routing/retrieval;
  narrative questions no longer routed to SQL; dataset-family SQL guard;
  per-document context cap (4) and an explicit truncation note.
* Identifier validation reused from the Phase 2.8 inventory (MMSI 9 digits,
  IMO check digit, Arabic-Indic/Persian digits) in `_find_vessel`; invalid
  identifiers are rejected with a message and never resolved.
* New tests: `backend/tests/test_phase31_routing.py` (49), plus one updated
  resolver test; new evaluation runner/assets `eval/phase31/*`.

## 3. Files changed

| File | Change |
|---|---|
| `backend/app/ssb/query.py` | routes, guards, identifier validation, source-key handling |
| `backend/app/ssb/inventory.py` | `western_digits`, Arabic-Indic digit normalization |
| `backend/app/generation/pipeline.py` | referent guard, narrative and SQL-family guards, context cap + truncation note |
| `backend/tests/test_phase31_routing.py` | new (49 tests) |
| `backend/tests/test_ssb_query.py` | resolver fixture IMOs made valid; invalid-IMO assertion added |
| `eval/phase31/bilingual_probe.py`, `bilingual_labels.json` | bilingual preparation |
| `eval/phase31/candidate_review_updates.json` | 7 re-review verdicts (frozen file untouched) |
| `eval/phase30/results/phase31_100c.json`, `eval/ssb/results/phase31_25.json`, `inventory_eval_phase31_inventory.json` | recorded runs |

## 4. Tests run and results

| Test | Result |
|---|---|
| `pytest tests` (container) | **505 passed, 52 skipped** |
| New routing/guard tests | 49 passed |
| 25-question public SSB set | 25/25 |
| 36-question vessel inventory | 36/36 |
| 100-question set | 96 auto pass / 4 fail (was 93/7) |
| NSPO | 62 companies, page 100 |

Commands: `docker run --rm -v ...:/work:ro rag-backend:1.0.12 sh -c "cd /work/backend && PYTHONPATH=/work/backend python -m pytest tests -q"`,
`python eval/ssb/run_ssb_eval.py --dataset questions.jsonl`, `python eval/phase30/run_baseline_diagnostic.py --dataset production_100_questions.jsonl`
against the isolated clone.

## 5. Baseline versus candidate evaluation

| Metric | Baseline | Candidate |
|---|---|---|
| Automated pass | 93 | 96 |
| Automated fail | 7 | 4 |
| Frozen-verdict score | 79 | 79 |
| Candidate re-review | - | 86 |
| p50 / p95 latency | 0.51 s / 17.43 s | 0.57 s / 17.64 s |

The aggregate cannot be compared naively: the frozen human verdicts are
unchanged, so the frozen score stays 79. The per-item comparison (7 improved,
0 regressed) and the re-review are the evidence of improvement.

## 6. Per-question improvements and regressions

Improved: `p_doc_files_en`, `p_mv_visits_en`, `p_geo_events_near_en`,
`p_st_categories_en`, `p_ab_canal_yesterday_en`, `p_ab_mmsi_from_news_en`,
`p_ds_total_records_en`.
Safer but incomplete: `p_ab_news_original_en`, `p_mv_nearby_en`.
Regressions: **none** - no question moved from a correct verdict to an
incorrect one, and no previously correct refusal became a confident answer.

## 7. Identity and numerical safety

* The invented MMSI for an unspecified news item is eliminated (referent guard).
* Name-only mentions never become identities in the inventory; the remaining
  blocker is `p_cd_sightings_en`, whose prose still lacks the NOT-identity label.
* Invalid MMSI/IMO are rejected explicitly; valid exact MMSI/IMO lookups are
  preserved (25/25).
* Numeric checks were not weakened. Wrong-table SQL is now rejected by the
  dataset-family guard; the checker itself was shown not to prove dataset
  attribution (documented).

## 8. Arabic-English results

* Arabic and English inventory questions return the same counts; 9 Arabic
  questions of the 100 set were re-run and their verdicts did not regress.
* Cross-lingual reranker scores remain 5-10x lower than same-language scores;
  calibration was **preparation only** (labelled probe set + experiment design),
  no threshold changed.
* Arabic sparse normalization was reused unchanged.

## 9. Remaining known limitations

* `p_cd_sightings_en`: name-based document mentions still lack the NOT-identity label (identity-safety blocker).
* `p_mv_nearby_en`: proximity now asks for two vessels, but no deterministic pair search without named vessels.
* Two automated failures are honest answers that the strict refusal check rejects (`p_ab_gap_cause_en`, `p_ab_canal_yesterday_en`).
* Cross-dataset joins are designed, not implemented.
* Generic retrieval still cannot distinguish "not retrieved" from "not permitted" in its not-found text.
* The summary route still favours the first document.
* 49 SSB documents remain `needs_review`; structured-table grants still differ by role.

## 10. Production-state verification

`rag-prod-api-1` and `rag-prod-worker-1` run `rag-backend:1.0.12`
(`sha256:dcd7a733c9be…`), api healthy, frontend healthy, `/api/health` 200,
DB revision `5d2c9a7b41e0`, documents 1037, chunks 12081, tables 194, Qdrant
8,913 points. Nothing was deployed, restarted, migrated or ingested in this
phase. The temporary clone was removed.

## 11. Candidate commit and image

| Item | Value |
|---|---|
| Branch | `phase31-routing-evidence` (from `bed5f32`) |
| Commits | `d13b300`, `844c7da` (plus documentation commit) |
| Candidate image | `rag-backend:1.0.14-candidate` |
| Digest | `sha256:efd0b4b5369b70169daea35a7e2e0b1e5e3e0df81d9e5d3a828527bd016e87ce` |
| Source | commit `844c7da`, Python 3.12.15, torch 2.15.0+cu132 |

## 12. Recommended next phase

Phase 3.2 should (a) close the identity-labelling blocker for name-based sightings,
(b) implement the approved cross-dataset association design with its targeted
evaluation, (c) replace the two strict refusal checks with evidence-aware
criteria, and (d) run the bilingual calibration experiment once the labelled set
is approved. Production deployment of 1.0.14-candidate requires separate
authorization after independent review.
