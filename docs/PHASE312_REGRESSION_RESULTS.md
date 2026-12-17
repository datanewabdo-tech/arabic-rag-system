# Phase 3.1.2 - regression results

Branch `phase312-global-identity-safety` from `18d4315`; all runs against an
isolated clone of the production database (production read-only).

## 1. Summary

| Suite | Baseline 1.0.12 | Phase 3.1.1 | Phase 3.1.2 |
|---|---|---|---|
| Backend unit suite | 411 pass / 52 skip | 521 pass / 52 skip | **545 pass / 53 skip** |
| Public SSB set (25) | 25/25 | 25/25 | **25/25** |
| 100-question automated | 93 pass / 7 fail | 99 / 1 | **100 / 0** |
| 100-question frozen verdicts | 79/100 | 79/100 | 79/100 |
| 100-question re-review | - | 87/100 | **90/100** |
| Vessel inventory (36) | 36/36 | 36/36 | **36/36** |
| NSPO | 62, page 100 | 62, page 100 | **62, page 100** |
| Arabic targeted suite | - | - | **11/11** (10 as chat_user + 1 as ssb) |

## 2. Cache behaviour

| Run | Cache | LLM calls | p50 / p95 |
|---|---|---|---|
| A - normal | production LLM cache in the clone | 8 real calls, 137 cache hits | 0.93 s / 18.39 s |
| B - uncached | `llm_cache` emptied in the clone only | **142 real calls**, 198,196 prompt / 10,294 completion tokens | 1.29 s / 25.95 s |

Both runs give 100/100 automated passes and the same frozen-verdict score
(79/100). Run B is a genuinely uncached evaluation; Run A is explicitly cached
and is not described as uncached.

## 3. Per-question changes (Run A vs the 1.0.12 baseline)

| id | Baseline | Candidate | Explanation |
|---|---|---|---|
| p_doc_files_en | FAIL / incorrect | PASS | Registry documentation inventory |
| p_cd_sightings_en | FAIL / incorrect | PASS | NAME-ONLY LEAD - NOT IDENTITY |
| p_ab_gap_cause_en | FAIL / correct | PASS | Cause-first answer + evidence-state rule |
| p_ab_mmsi_from_news_en | FAIL / incorrect | PASS | Referent guard, no MMSI invented |
| p_ab_canal_yesterday_en | FAIL / incorrect | PASS | Dataset-specific coverage |
| p_ds_total_records_en | FAIL / incorrect | PASS | Registry document count |
| p_mv_nearby_en | FAIL / incorrect | PASS | Bounded all-vessel proximity, labelled |
| p_ab_news_original_en | PASS / incorrect | PASS | Accurate sample vs upstream |
| p_id_ambiguous_en | PASS / incorrect | PASS | Actual ambiguity inventory |
| p_ab_now_en | PASS / correct | PASS | Coverage state instead of history |
| p_ab_sanctioned_en | PASS / - | PASS | Missing-input statement (no referent exists standalone) |
| p_ab_fixes_original_en | PASS / correct | PASS | Sample vs upstream, same figures |

No previously correct answer regressed. Eight answers received an additional
identity caveat (listed in `PHASE312_GLOBAL_IDENTITY_SAFETY.md`); four of them
were already correct, and the caveat is truthful (the visible evidence lacks the
identifier), so none was turned into an incorrect answer.

## 4. Re-review

New verdicts are in `eval/phase312/candidate_review_updates.json` (3 entries:
news-upstream, ambiguity inventory, all-vessel proximity). The Phase 3.1 file
and the frozen review file are unchanged (`git diff` empty). Applying frozen +
Phase 3.1 + Phase 3.1.2 verdicts gives **90/100**.

## 5. Frozen assets

`eval/ssb/production_100_questions.jsonl`, `eval/ssb/questions.jsonl`,
`eval/phase31/candidate_review_updates.json` and
`eval/ssb/production_100_review.json` are byte-unchanged.

## 6. Limitations

* 12 of the 100 questions are Arabic; the targeted Arabic suite adds 11.
* The re-review is one reviewer's reading with written reasons.
* Run B's p95 (25.95 s) is close to the 30 s target under a cold cache.
