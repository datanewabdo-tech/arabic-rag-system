# Phase C - readiness corrections (2026-12-15)

Corrective phase after the Phase B readiness audit. Goal: fix the four blocking
defects it found (R1/R2 warning-as-answer, C05 narrative question routed to
`table_calc`, S6 resolution attribution, Hacker News `review_ok` visibility) and
then decide, on measurements, whether the build can be called a 1.0.7 candidate.

**Read-only for the running system.** No image was rebuilt, no tag created, no
document re-ingested, and no PostgreSQL row, Qdrant point, upload or volume was
changed. The 1.0.6 rollback image and its source are untouched. The sealed set
was not edited and was run only once at the end, as the independent comparison
(its file hash is unchanged: see `docs/PHASE_C_BASELINE.md`).

Builds compared:

| Label | What it is | How it was run |
|---|---|---|
| 1.0.6 baseline | image `rag-backend:1.0.6` (`ec29cf198518`), `/app/app` copied to `/tmp/basepkg2` | `PYTHONPATH=/tmp/basepkg2:/app` |
| Phase C final | branch `fix/phasec-readiness-corrections`, code copied to `/tmp/phasec3` (not built, no image, no tag) | `PYTHONPATH=/tmp/phasec3:/app` |

Model, vLLM, BGE-M3, reranker, Qdrant, PostgreSQL and Redis were untouched;
`RETRIEVAL_INCLUDE_NEEDS_REVIEW=false` throughout.

---

## 1. Code changes

### R1/R2 - a warning could become the answer (blocking)

* `backend/app/generation/answer_state.py` (new) separates the model's answer
  body from the machine notes this pipeline appends. The note patterns are the
  exact sentences the pipeline emits, so a model paragraph that merely starts
  with "Note:" stays content.
* `QueryPipeline._generate`: refusal/empty is decided *before* verification;
  notes are kept out of every later verifier's input and re-attached only next
  to a supported answer.
* `QueryPipeline._finish`: strips notes, so a warning-only completion can never
  be returned as `not_found=False`.
* The unreliable-table check no longer replaces a whole answer with its
  warning: when every sentence is affected the answer is kept and the warning
  is shown beside it.

### C05 - narrative question answered from the wrong table (blocking)

* `_table_match_detail` keeps the original table-ranking score and adds a
  separate column-name-hit signal. With strong text evidence
  (`rerank >= 0.8`), a table whose column names contain none of the question's
  terms is not used.
* `_sql_result_useful` rejects a result that states only one side of a status
  pair the question asks for ("which were met, and which were missed").

### S6 - resolution/year attribution (blocking)

* `designation_conflicts` (in `safety.py`): for questions that ask which legal
  instrument performed an action (listed, designated, ...), each
  instrument-year pair in the answer is checked against the passage lines. The
  line that matches the question's wording is scored with the action word
  weighted x3. If a different instrument's line scores clearly higher, the
  answer is regenerated once with that line quoted; the retry is kept only if
  it reduces the conflicts.
* The retriever's translation is used only to locate the line, never to require
  a value. No resolution is hard-coded.

### Hacker News - `review_ok` visibility (blocking)

* `version_points` now stamps `review_ok = not flagged_units` (the units'
  authoritative `needs_review` state) instead of `version.status == ready`.
  Points are built while the version is `EMBEDDING`, so the old code stamped
  every normally ingested document `review_ok=false`; retrieval then excluded
  it forever.
* `QdrantIndex.set_review_ok(version_id, ok)` added as the non-destructive
  repair path. **Existing points are not repaired** (data operation, needs
  authorisation): see section 5.

### Docs

`docs/DECISIONS.md` D-048 to D-051 record the four decisions and their
alternatives.

---

## 2. Tests

| Suite | Result |
|---|---|
| New regression tests (`test_answer_state.py`, table/status/designation cases in `test_accuracy_hardening.py`, `version_points` in `test_indexing.py`) | pass |
| Focused files (`test_answer_state`, `test_accuracy_hardening`) | 41 passed |
| Full backend + eval suite | **372 passed, 51 skipped, 1 failed** |

The one failure is `eval/tests/test_parse_corpus.py::test_every_text_fact_extracted`
(a corpus/Docling extraction expectation). It is parsing-only: every file this
phase changed is in generation, indexing, retrieval, tests and docs, so the
parsing code is byte-identical to the base commit. It is an environmental
corpus failure, not a Phase C regression. The skips are the Postgres/Qdrant
integration tests (those services are not reachable from the test environment).

Nothing was mocked or hard-coded to make a test pass; every evaluation number
below comes from the real pipeline against the running services.

---

## 3. Evaluation results (final code)

Same files, same roles, same scorer as Phase B.

| Set | 1.0.6 | previous candidate | **Phase C final** |
|---|---|---|---|
| Abstention (12) | 9/12 | 7/12 | **11/12** |
| Completeness (13) | 10/13 | 11/13 | **11/13** |
| Live regression set (24) | 20/24 | 20/24 | **21/24** |
| Sealed set (6) | 4/6 | 4/6 | **4/6** |

Per-item changes that matter:

* Abstention: A01, A03, A04, A10 now return a real refusal with
  `not_found=True` (they were warning-only replies). A03/A04 were the measured
  regression of the previous candidate.
* Completeness: C05 now answers from page 29 with all six components (route
  `fact`, 17.9 s); it was answered from an unrelated page-64 row before.
* Live 24: the fresh 1.0.6 baseline run today scored 20/24 and the final code
  21/24 - all three long-context items pass (`gdp_inflation_2728` was the one
  failing on the baseline). The remaining failures are the same on both builds:
  `vat_construction_crude_ar`, `military_sectors_ar`, `rsf_total`.

A first 24-question run of the corrected code scored 17/24. Three items
(`vat_construction_en`, `table8_final_year`, `long_tax_list`) had regressed for
two real reasons - a re-weighted table ranking that offered the wrong table to
SQL, and correct answers being replaced by an unreliable-table warning - both
fixed before the numbers above (D-048/D-049). No sealed result was used for
these decisions.

---

## 4. Remaining failures (honest list)

| Item | Build(s) | What happens | Class |
|---|---|---|---|
| A07 UDHR death penalty | 1.0.6 and final | answers that Article 12 mentions the death penalty (it is about arbitrary interference) instead of refusing | pre-existing (R5) |
| C09 UDHR Article 23 | 1.0.6 and final | summarises Article 22 (social security) and attributes it to Article 23 | pre-existing (R4) |
| C13 SOE counts | 1.0.6 and final (flaky) | gives the 74 % public-investment share but omits 207 / 59 | pre-existing (R6) |
| `vat_construction_crude_ar` | both | misses 0.27 / 0.21 | pre-existing |
| `military_sectors_ar` | both | none of the expected sectors | pre-existing |
| `rsf_total` | both | misses the total / share | pre-existing |
| S2 IMF quota (AR) | all builds | correct value 2,037.10, cited page 64 which contains it; the item expects page 7 | dataset page-expectation artefact (unchanged item) |
| Hacker News stories | n/a | the code is fixed but the 51 existing points still say `review_ok=false` | needs an authorised repair |

---

## 5. Hacker News: what is fixed and what is not

Read-only evidence: `news.txt.txt` has 51 points, version `ready`, no unit
flagged `needs_review`, and all 51 points carry `review_ok=false`. Across the
whole collection (915 points) the only `review_ok=false` points are:

| points | version status | document |
|---|---|---|
| 61 | needs_review | TARANIS_DOCUMENTATION_AR.md (intentional, D-043) |
| 56 | needs_review | TARANIS_DOCUMENTATION_EN.md (intentional) |
| 51 | ready | **news.txt.txt** (the bug) |

The code fix makes every future indexing correct, but it cannot change points
that are already stored. Repair, if authorised, is one of:

1. `QdrantIndex.set_review_ok(version_id, True)` for `news.txt.txt` (51 points,
   payload-only, no re-ingestion, no document change); or
2. re-ingest that document (re-parses and re-embeds - more invasive).

Option 1 is the smallest change and is why the helper was added. It has not
been run.

---

## 6. Sealed set (final independent comparison)

The sealed file was unchanged (`sha256 6575DA...C25CD7`) and was run once,
last, after every other measurement.

| id | 1.0.4 | 1.0.6 | previous candidate | **Phase C final** |
|---|---|---|---|---|
| S1 IMF quota (EN) | F | P | P | **P** |
| S2 IMF quota (AR) | F (page) | F (page) | F (page) | **F (page)** |
| S3 current account (EN) | P | P | P | **P** |
| S4 current account (AR) | P | P | P | **P** |
| S5 SOE counts (EN) | F | P | P | **P** |
| S6 Houthi listing | P (hedged) | F | F | **F** |
| **Total** | **3/6** | **4/6** | **4/6** | **4/6** |

* **S6 is still wrong and is the unresolved blocking defect.** The final answer
  is "Resolution 2216 (2015)" for the terrorist listing. The generic
  instrument-year attribution check (section 1) did not change this answer; the
  retry it can request was either not triggered or not accepted. The source
  line that states the listing is "2624 (2022) listed the Houthis", and the
  page also states "2216 (2015) imposed the arms embargo" - both pairs exist
  verbatim in the passage, so a presence check cannot see the error, and the
  stored Arabic line is corrupted enough that the selection remains hard. No
  resolution is hard-coded and the sealed item was not used to tune the check.
* **S2** is the unchanged page-expectation artefact: the answer (2,037.10
  million SDR) is correct and the cited page 64 contains the value; the item
  expects page 7. The item was not modified.
* S1/S3/S4/S5 pass on the final code.

---

## 7. Verdict

**Not a 1.0.7 candidate yet.** Of the four blocking defects from the readiness
audit:

| Defect | Status |
|---|---|
| R1/R2 warning-only answers | **fixed and measured** - abstention 9/12 -> 11/12, no warning-only response |
| C05 narrative question in `table_calc` | **fixed and measured** - C05 passes from page 29 |
| S6 resolution attribution | **not fixed** - sealed answer is still 2216 (2015) |
| Hacker News `review_ok` visibility | **code fixed, not closed** - existing 51 points still invisible until an authorised repair |

The build is better than 1.0.6 on every non-sealed set (abstention 11/12 vs
9/12, live 24-question set 21/24 vs 20/24, completeness equal at 11/13, sealed
equal at 4/6), and the three regressions found during Phase C were fixed
before those numbers. But one blocking defect remains open and one is only
half-closed, so the honest answer is that 1.0.7 is not justified yet.

What would close it:

1. S6: an attribution mechanism that actually changes the answer (or makes the
   route refuse), verified on the sealed set in one final run.
2. Hacker News: authorise the 51-point `review_ok` repair, then re-run the four
   stored questions and confirm they retrieve `news.txt.txt`.

No tag, merge, image rebuild, deployment or data repair was performed.
