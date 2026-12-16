# SSB Phase 2.2 - corrections

Status of every item is one of: **Implemented**, **Tested**, **Independently
verified**, **Partially verified**, **Deferred**, **Not tested**.

## 1. Task A - vessel identity labelling (Implemented, Tested, Verified live)

The Phase 2.1 audit found that one sentence mixed two datasets:

> Tracked vessel records: 24; 22 of them have AIS fixes in the sample.
> Distinct MMSI: 22; distinct IMO: 23.

`22` was the number of distinct MMSI **in the AIS fixes**, while the
tracked-vessel table has **23** distinct MMSI (24 records, one MMSI shared).

Correction in `app/ssb/query.py::_stats_answer` (source, not a display patch):

```
Tracked-vessel table (source tracked-vessels): 24 records; 23 distinct MMSI; 23 distinct IMO.
AIS fixes dataset (source fixes.csv): 8250 fixes; 22 distinct MMSI; 22 vessels represented.
```

Arabic:

```
جدول السفن المتتبعة (المصدر tracked-vessels): 24 سجلًا؛ 23 MMSI مميزة؛ 23 IMO مميزة.
بيانات نقاط AIS (المصدر fixes.csv): 8250 نقطة؛ 22 MMSI مميزة؛ 22 سفينة ممثلة.
```

All values are computed from the two datasets at query time (no number is
hard-coded). Regression tests:

* `backend/tests/test_ssb_query.py::test_tracked_counts_are_labelled_by_dataset`
  (unit, English labels and values, Arabic labels);
* `eval/ssb/questions.jsonl` item `stats_tracked_en` now requires the labels
  `Tracked-vessel table` and `AIS fixes dataset` as well as the numbers;
* the independent source check (Phase 2.1) confirmed 24 records / 23 MMSI /
  23 IMO in the vessel table and 22 MMSI among the fixes.

The item passes in the Phase 2.2 SSB run.

## 2. Evaluation data encoding defect (Implemented, Tested)

While re-running the evaluation, the new Arabic item `ds_vessel_ar` was routed
to small talk. Root cause: the question had been appended to
`eval/ssb/questions.jsonl` from a PowerShell argument, and the Arabic text was
written as `?? ???????? ...` (console encoding), not as Arabic. It was not a
system defect.

The line was rewritten with a UTF-8-safe script; the item now passes
(metadata route, 0.02 s). Lesson recorded: Arabic literals for evaluation data
must be written through files, never through console arguments.

## 3. Other corrections in this phase

| Task | Status | Document |
|---|---|---|
| Dataset inventory and provenance | Implemented, Tested, Verified live | `SSB_PHASE22_DATASET_INVENTORY.md` |
| Cross-dataset association policy | Implemented (name-based, clearly labelled), Tested | `SSB_PHASE22_CROSS_DATASET_POLICY.md` |
| `needs_review` review | Reviewed; headline rule proposed, not implemented | `SSB_PHASE22_QUALITY_REVIEW.md` |
| Sealed evaluation preparation | Verified by inspection; execution not authorised | `SSB_PHASE22_SEALED_EVALUATION_PROCEDURE.md` |
| Production image preparation | Plan + candidate image verification | `SSB_PHASE22_IMAGE_BUILD_PLAN.md` |
| Authenticated concurrency isolation | **Deferred** by instruction; future production-hardening task | `SSB_PHASE22_FINAL_READINESS.md` |
