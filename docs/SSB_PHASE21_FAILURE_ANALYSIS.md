# SSB Phase 2.1 - failure analysis

Two things are analysed independently: the claimed English evaluation failures
and the one failing backend test. The code was not modified during this audit.

## 1. The reported "20/22 English" result

**Claim in the audit request: "Development SSB evaluation: 20/22 English
questions passed." - CONTRADICTED.**

No recorded run produced 20/22. The preserved run artefacts
(`/tmp/ssb_code2/eval/ssb/results/` in the api container, and
`eval/ssb/results/` in the repository) are:

| Run | Date | Result |
|---|---|---|
| `ssb_eval_pilot.json` | 2026-12-16 11:38 | 8/10 |
| `ssb_eval_pilot_final.json` | 2026-12-16 11:58 | 9/10 |
| `ssb_eval_phase2.json` | 2026-12-16 15:42 | 16/22 |
| `ssb_eval_phase2_final.json` | 2026-12-16 15:51 | 21/22 |
| `ssb_eval_identity.json` | 2026-12-16 15:52 | 1/1 (the corrected item alone) |
| `ssb_eval_audit.json` | 2026-12-16 (this audit) | **22/22** |

The most likely origin of "20/22" is the phrase "20 English items" (the set has
22 items, 2 of them Arabic), not a measured 20/22. The Phase 2 report therefore
overstates rigour in one place: its 22/22 figure was assembled from the 21/22
run plus the single corrected item, not from one clean full run. This audit
re-ran the whole set once, unchanged code, and obtained **22/22**, which
supports the final number but not the way it was first presented.

## 2. The actual evaluation failures

The only full-set run with failures in the final code state is
`ssb_eval_phase2.json` (16/22): six items failed:

| Item | Route | Failure | Root cause | Current status |
|---|---|---|---|---|
| stats_tracked_en | table_calc | numbers 24/22/23 absent | the SSB pre-filter matched only the singular `vessel`; "vessels" never reached the deterministic layer, so free SQL answered | PASS in the audit run |
| stats_gaps_en | table_calc | GASLOG WELLINGTON absent | same routing gap | PASS |
| movement_variant_en | fact | "No AIS fixes" absent | the route hint had no "where was" intent | PASS |
| geo_boundary_en | fact | "boundary" absent | no geographic intent for a named area | PASS |
| proximity_en | compare | "possible association" absent | the `compare` route had no SSB hook and "near each other" was not an intent | PASS |
| cross_events_en | fact | "exact identifier" absent | "associated with" was not an intent | PASS |

Classification: **intent detection and route plumbing defects**, not retrieval,
data or generation defects. They were real functional defects at the time (the
deterministic layer simply did not run for those phrasings), and they were
corrected by D-060. The independent audit run now passes all six.

The single failure of the 21/22 run (`vessel_identity_en`) was different: the
answer (MMSI 636018325, IMO 9162643, cited to the vessels report) was correct,
but the evaluation expected one specific source file. Classification:
**evaluation design issue**, not a system defect. The check was corrected to
accept any valid identity source.

## 3. The failing backend test

Test: `eval/tests/test_parse_corpus.py::test_every_text_fact_extracted`.

Commands executed:

```bash
cd /mnt/d/arabic-rag-system && PYTHONPATH=backend:. PARSING_DOCLING_ARTIFACTS_PATH=/mnt/d/arabic-rag-system/models/docling backend/.venv/bin/python -m eval.parse_check --corpus eval/corpus
```

Result (reproduced in this audit):

```
MISS   pdf/restricted/restructuring_plan_2027.pdf [pdf/restricted/restructuring_plan_2027.pdf p.1] restr.merge: 'دمج إدارتي العمليات والصحة والسلامة والبيئة'
parsed 47, failed 3 (as expected: True); text placements found 103/104
```

One Arabic text fact in one restricted PDF page is not extracted; the 3 failed
files are the intentionally damaged/password-protected ones the corpus
generator marks "as expected". The test requires zero misses.

Evidence that Phase 2 did not introduce it:

* `git diff 13c414e..e9e6b0f -- backend/app/ingestion/parsers ...` is **empty**:
  the parsing code is identical to the Phase 2 baseline.
* The last commits touching the parsers or this test are old
  (`1322902`, `13c824b`, `b515831`), long before the SSB work.
* The same test failed in the Phase C full run (372 passed / 1 failed) and the
  Phase D full run (378 passed / 1 failed), both before this phase.

Classification: **CONFIRMED PRE-EXISTING and ENVIRONMENT-RELATED** (reproducible
here, depends on the eval corpus and Docling model artifacts), **not newly
introduced, not aggravated**. Recommendation: keep tracking it as a known
extraction limitation on that PDF; it is not an SSB blocker.
