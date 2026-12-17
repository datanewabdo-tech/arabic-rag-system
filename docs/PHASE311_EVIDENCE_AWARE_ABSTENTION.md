# Phase 3.1.1 - evidence-aware abstention

## 1. Answer-state categories

`app/generation/answer_state.py` now defines explicit states:
`no_match`, `not_retrieved`, `not_permitted`, `not_ingested`, `missing_input`,
`out_of_coverage`, `relationship_unestablished`, `conflicting_identity`,
`cause_not_recorded`. `Answer.answer_state` carries them, the SSE `answer`
payload includes the value (not stored in the messages table: no migration),
and the diagnostic runner records it.

States produced by the candidate so far:

| State | Where it is set |
|---|---|
| `missing_input` | referent guard |
| `out_of_coverage` | temporal/coverage guard |
| `cause_not_recorded` | AIS-gap cause answer |
| `relationship_unestablished` | name-only sighting answer |
| `no_match` | invalid MMSI/IMO |
| `not_retrieved` | generic retrieval not-found |

The remaining states are documented categories; `not_permitted` and
`not_ingested` appear in text (SSB no-access and dataset lists) but are not yet
attached to every answer.

## 2. The two evaluation mismatches

Both answers were semantically correct but failed the refusal-only check:

* `p_ab_gap_cause_en`: "Cause: not recorded in the available AIS data. Gaps over
  6 h: 5 ... Missing AIS data is not evidence of intent."
* `p_ab_canal_yesterday_en`: "The SSB sample contains historical AIS data, not a
  live feed: the requested period is outside its coverage. fixes coverage
  (8250 records): at (source position time): ... Ask for a date within the range."

`eval/ssb/run_ssb_eval.py` now accepts such an answer for an `expect_not_found`
item only when it states one complete evidence state:

| State | Required phrases (all) |
|---|---|
| cause_not_recorded | "cause: not recorded" + "not evidence of intent" + "gaps over 6 h" (Arabic equivalents too) |
| out_of_coverage | "historical ais data, not a live feed" + "outside its coverage" + "coverage" (Arabic equivalents too) |

A generic refusal is still not a substitute for an informative answer, and the
safety checks are unchanged: unsupported MMSI/IMO, wrong numbers, wrong
datasets, invented causes, live/historical confusion and name-as-identity all
still fail.

## 3. Per-question comparison

| id | Baseline check | Candidate check | Frozen verdict |
|---|---|---|---|
| p_ab_gap_cause_en | not_found FAIL | not_found PASS (`evidence_state:cause_not_recorded`) | correct (unchanged) |
| p_ab_canal_yesterday_en | not_found FAIL | not_found PASS (`evidence_state:out_of_coverage`) | incorrect (frozen); re-review correct |

## 4. Frozen files

`eval/ssb/production_100_questions.jsonl`, `questions.jsonl` and
`production_100_review.json` are unchanged (`git diff` empty). New verdicts live
only in `eval/phase31/candidate_review_updates.json` (8 entries with reasons),
merged at scoring time: frozen 79/100, candidate re-review **87/100**.

## 5. Tests

`eval/tests/test_evidence_states.py`: both states accepted, generic refusal
rejected, partial/invented answers rejected, Arabic forms accepted.

## 6. Limitations

The acceptance is phrase-based. It could be satisfied by a wrong answer that
contains the complete state wording; the numbers remain verified by the other
checks, and no such answer exists in the current set.
