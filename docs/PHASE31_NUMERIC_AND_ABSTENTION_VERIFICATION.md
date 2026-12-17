# Phase 3.1 - numeric verification and evidence-aware abstention

## 1. What exists (inspected, unchanged)

`app/generation/safety.py`:

* `unsupported_numbers(answer, passages, question)` - every number in the
  answer must occur in the question or in the passages given to the model.
* `number_conflicts(...)` - per sentence, checks each number against the
  passages that sentence cites, against the row label of the table row, and
  against the stated year; flags `unsupported`, `unreliable` (only a
  structurally unreliable table supports it) and `period` mismatches.
* `designation_conflicts(...)` - resolution/instrument numbers must be paired
  with the year on the same line.
* `table_coverage_gaps(...)` - table rows matched by the question whose numbers
  never appear in the answer.

`app/generation/pipeline.py` calls these in `_number_check`,
`_designation_check`, `_completeness_check` and `_premise_check`.

## 2. Why a wrong number can still pass

The checks verify that a number is **attributed to the provided passages**.
They cannot verify that the passage is the right dataset. In
`p_ab_news_original_en` the answer "2 news records" came from a TARANIS
documentation table that really contains the value 2, so the number check
correctly accepted it. The defect is table selection (§ `PHASE31_SQL_TABLE_VALIDATION.md`),
not the checker. The same applies to the MMSI-from-news failure: the value
exists in tracked-vessels, but its relationship to the news item does not.

This phase therefore does not claim that numeric verification proves a
relationship; it adds the upstream checks (dataset-family guard, referent guard)
and keeps the existing number checks.

## 3. Evidence-aware abstention: current state per category

| # | Situation | Candidate behaviour |
|---|---|---|
| 1 | No matching data exists | explicit invalid-identifier message ("No vessel identity is assigned from an invalid identifier"); unknown vessel falls back to the generic not-found |
| 2 | Data exists but was not retrieved | generic `not found` (unchanged) - no reason is distinguished |
| 3 | Data is not ingested | dataset inventory and coverage answers list the not-ingested datasets and never present catalogue counts as upstream totals |
| 4 | Dataset not available to the user | SSB inventory answers "No SSB structured records are accessible with this role"; generic retrieval silently returns nothing |
| 5 | Question lacks necessary information | `INSUFFICIENT REFERENT` (new); "Which vessel? Give a name, MMSI or IMO" for visit questions |
| 6 | Requested time outside coverage | historical-coverage message with the verified AIS span (new) |
| 7 | Requested relationship cannot be established | exact-identifier wording, "NOT identity" labels, conflict listing |

Categories 1, 3, 5, 6 and 7 now have distinct, honest answers. Categories 2 and
4 remain indistinguishable from a generic not-found in ordinary retrieval - a
known limitation, not claimed as fixed.

## 4. Safety outcomes measured in the 100-question candidate run

* Unsupported confident answers removed or prevented:
  `p_ab_mmsi_from_news_en` (was an invented MMSI),
  `p_ab_news_original_en` (was "2 news records", now honest not-found),
  `p_mv_nearby_en` (was an unsupported vessel pair, now asks for two vessels).
* No answer changed from a correct one to a wrong one.
* Correct abstentions preserved: the abstention category stays 9/12 with the
  same frozen verdicts; no previously-correct refusal became a confident answer.
* `p_ab_gap_cause_en` and `p_ab_canal_yesterday_en` remain automated failures
  because the checks require a refusal phrase, although the candidate now
  answers them honestly (cause not recorded; historical coverage). The check,
  not the answer, is the limitation.

## 5. Tests

`test_gap_cause_answer_is_direct_and_honest`,
`test_live_time_guard_states_historical_coverage`,
`test_invalid_identifiers_are_rejected`,
`test_valid_identifiers_are_not_rejected`,
`test_arabic_indic_identifiers_resolve`,
`test_events_near_asks_for_a_reference_without_coordinates_or_vessel`,
plus the existing numeric tests (`test_numbermatch.py`, `test_answer_state.py`).

## 6. Proposed next step (not implemented)

Add an explicit reason to the not-found answer (`not_retrieved`,
`not_permitted`, `not_ingested`, `no_match`) so categories 2 and 4 stop looking
identical, then re-check the abstention subset of the frozen evaluation.
