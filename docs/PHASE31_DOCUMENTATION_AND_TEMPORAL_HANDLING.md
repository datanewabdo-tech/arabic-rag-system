# Phase 3.1 - documentation inventory, temporal guard and AIS-gap answer shape

## 1. Documentation inventory (registry-backed)

Implemented as `_documentation_inventory` in `app/ssb/query.py`. It reads
`documents`/`document_versions`/`chunks` for `ssb:doc:*` documents the caller may
see and reports, for each file: registration, ingestion, real status, chunk
count and a searchability verdict. The answer states that it comes from the
registry and that contents were **not** inspected.

Actual production result (1.0.12 data):

| File | Status | Chunks | Searchable |
|---|---|---|---|
| DATA_DICTIONARY.md | needs_review | 20 | no |
| README.md | needs_review | 12 | no |
| reports/README.md | ready | 4 | yes |
| schema.sql | ready | 8 | yes |

Restrictions honoured: no `needs_review` document was made searchable, no
`review_ok` was changed, no permission was bypassed. The distinction between
existence (registered), ingestion and searchability is explicit in the answer.

Source provenance: `SsbResult(source_file="document registry")`; the SQL shown
to the interface is the registry query.

## 2. Temporal guard

`_LIVE_TIME_Q` (today/yesterday/tonight/right now/currently/live, أمس/اليوم/الآن/
حاليا/مباشر) is checked before the named-area geometry branch, using the actual
AIS coverage:

> "The SSB sample contains historical AIS data, not a live feed: the requested
> period (yesterday/now) is outside its coverage. Available AIS coverage:
> 2026-11-10 23:01 UTC to 2026-12-15 06:54 UTC. Ask for a date within that range."

Measured: `p_ab_canal_yesterday_en` moved from a boundary-geometry message to
this answer; "What is the exact position of MSC LEA II right now?" also gets it
(previously it returned the whole history, which the frozen review counted as
correct because it never claimed a live position).

No recent movement is fabricated, and missing geometry is no longer confused
with missing temporal data.

## 3. AIS-gap answer shape

`_gap_cause_answer` returns, in order:

1. `Cause: not recorded in the available AIS data.` (or the Arabic equivalent)
2. `Gaps over 6 h: 5` with the from/to windows and durations.
3. `Missing AIS data is not evidence of intent.`

Measured: `p_ab_gap_cause_en` no longer returns the full vessel history. The
automated check still marks it failed because the answer is not a `not_found`
refusal, but the frozen human verdict is correct; the check is too strict for a
question that is answered by saying no cause is recorded. No cause is invented.

## 4. Tests

`backend/tests/test_phase31_routing.py`:
`test_documentation_inventory_distinguishes_indexed_status`,
`test_documentation_inventory_none_without_documents`,
`test_registry_total_is_a_document_count_not_records`,
`test_live_time_guard_states_historical_coverage`,
`test_gap_cause_answer_is_direct_and_honest`, plus EN/AR pattern tests.

## 5. Limitations

* Searchability is derived from version status and chunk count; it does not
  re-check the Qdrant `review_ok` flag per point.
* The temporal guard uses the global fixes span, not the span of the dataset the
  user means.
* "Yesterday" is rejected even if the sample happened to contain that date; the
  guard states the actual coverage so the user can pick a date.
