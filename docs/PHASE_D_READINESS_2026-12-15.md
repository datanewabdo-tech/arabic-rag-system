# Phase D - final 1.0.7 readiness (2026-12-15)

Continues Phase C (`docs/PHASE_C_READINESS_2026-12-15.md`). Goal: resolve S6,
prepare the Hacker News visibility repair, investigate the last abstention
failure, and measure everything again.

**Safety:** no persistent data was changed. No Qdrant point, PostgreSQL row,
document, upload or volume was modified; no document was re-ingested; no image
was rebuilt; nothing was tagged, merged or deployed. `rag-backend:1.0.6`
(`ec29cf198518`) and its source remain untouched. The sealed file is unchanged
(`sha256 6575DA...C25CD7`, verified before and after).

Working branch: `fix/phased-final-readiness` (from the Phase C commit
`de0142f`). Starting state: `docs/PHASE_D_BASELINE.md`.

---

## 1. S6 - Houthi resolution attribution

### Evidence in the source

`houthi.ocr.areng.300dpi.pdf` page 6 (the section on the legal basis of the ban)
does contain all three resolutions, each with its year:

| line (stored text) | instrument | what it did |
|---|---|---|
| `القرار 2140 (2014) أنشأ نظام العقوبات على اليمن` | 2140 | created the Yemen sanctions regime |
| `القرار 2216 14)أبريل )2015 فرض حظر سلاح على الحوثيين` | 2216 | arms embargo on the Houthis |
| `shall 2624) 2022( أدرج الحوثيين ...` | 2624 | **listed the Houthis** |

Page 24 is a bibliography that also lists both `2216 (2015)` and `2624 (2022)`.

### Where it went wrong

The trace (`eval/diagnostics/trace_s6_phasec.json`) shows:

* Retrieval is weak but not the loss: page 24 ranks first (rerank 0.23), page 6
  third (0.028), page 4 fourth; all three reach the prompt, and the 2624 line is
  in the prompt.
* Generation answers `Resolution 2216 (2015)`: the model pairs the question's
  action with the clearest nearby instrument (2216, arms embargo) instead of the
  garbled listing line.
* The designation check fired and quoted the 2624 line, but the long hint was
  ignored and the retry repeated 2216.

So this is an **attribution** failure, not a retrieval or chunking loss: the
evidence is present, the model does not bind it to the question's action.

### Correction

D-052: the designation retry now quotes the matching line and says, in two
sentences, to attribute the answer to the instrument on that line; the retry is
kept only when it reduces the conflicts. No resolution is hard-coded and the
sealed item was not edited.

Result (same pipeline, trace `eval/diagnostics/trace_s6_phasec_final.json`):

> The UN resolution that listed the Houthis as a terrorist group is
> Resolution 2624, which was adopted in 2022 [2].

2624/2022 is now both supported by the quoted source line and cited ([2] = page
6). The sealed run is reported in section 5.

---

## 2. Hacker News visibility repair

Manifest: `docs/PHASE_D_REVIEW_OK_MANIFEST.json` (read-only dry run of the
existing collection).

| points | version status | flagged units | document | expected `review_ok` | repair |
|---|---|---|---|---|---|
| 51 | ready | 0 of 1 | `news.txt.txt` (`a4cb0666-b0d0-4a57-bba2-c83f02b8fcb4`) | true | **51 points** |
| 56 | needs_review | 7 of 42 | TARANIS_DOCUMENTATION_EN.md | false | none (correct) |
| 61 | needs_review | 7 of 42 | TARANIS_DOCUMENTATION_AR.md | false | none (correct) |

No other version disagrees with its authoritative state (15 versions, 915
points). The 51 point ids are in the manifest.

**Code status:** fixed in Phase C (`review_ok` from the units' review state,
D-050) and covered by `tests/test_indexing.py`.

**Repair tooling:** `app.services.review_repair` plus the CLI command
`python -m app.cli repair-review-ok` (dry-run by default; `--apply --backup F`,
`--restore F`, `--verify`, `--json F`). It writes only the `review_ok` field of
the listed points, is idempotent and saves the previous values first.

**Tested:** `backend/tests/test_review_repair.py` on a throwaway in-memory
Qdrant: scoped manifest, apply, idempotent second apply, exact restore, and the
`set_review_ok` helper. It never touches the running collection.

**Exact commands** (the first is read-only; the rest are the authorised
operation, NOT executed):

```bash
# read-only report
docker compose -f docker-compose.prod.yml exec api python -m app.cli repair-review-ok --json /tmp/review_ok_manifest.json

# the real repair (needs explicit authorisation)
docker compose -f docker-compose.prod.yml exec api python -m app.cli repair-review-ok --apply --backup /data/backups/review_ok_<timestamp>.json

# verification / rollback
docker compose -f docker-compose.prod.yml exec api python -m app.cli repair-review-ok --verify
docker compose -f docker-compose.prod.yml exec api python -m app.cli repair-review-ok --restore /data/backups/review_ok_<timestamp>.json
```

Status: **code fix complete; repair tooling tested; persistent data repair
pending authorisation.** The four stored Hacker News questions can only be
re-run after that repair.

---

## 3. Remaining abstention failure (A07)

A07: "What does the Universal Declaration of Human Rights say about the death
penalty?" The UDHR never mentions the death penalty. The answer claimed
Article 12 mentions it and that "this implies that the death penalty could be
applied", quoting Article 11(2)'s penalty wording under Article 12.

Class: **premise confabulation** - not retrieval (all UDHR pages were retrieved)
and not a threshold problem. A deterministic term check cannot see it (the
topic may be phrased as a synonym or in another language).

Correction (D-053): for document-topic questions, a short JSON premise check
asks whether any source addresses the topic; if not, the answer is regenerated
once with an explicit instruction, and the retry is kept only if it states the
absence (otherwise the fixed refusal is returned). A wrong verdict can never
delete a supported answer silently.

Result: A07 now returns `not_found=True` with the explicit refusal (17.3 s).

---

## 4. Phase C improvements preserved

The final code keeps the Phase C changes: warning/answer boundary and
refusal-before-verification (D-048), table column-name guard and SQL status
coverage (D-049), unit-based `review_ok` (D-050), designation attribution
(D-051/D-052). The final runs in section 5 are the regression proof.

---

## 5. Evaluation results

Same datasets, roles, scorer and services as Phase C.

| Set | 1.0.6 | Phase C | **Phase D final** |
|---|---|---|---|
| Abstention (12) | 9/12 | 11/12 | **12/12** |
| Completeness (13) | 10/13 | 11/13 | **11/13** |
| Live regression set (24) | 20/24 | 21/24 | **21/24** |
| Sealed set (6) | 4/6 | 4/6 | **5/6** |

Remaining failures, all pre-existing and identical to the 1.0.6 baseline run
(re-run today for the comparison):

| Item | What happens |
|---|---|
| C09 UDHR Article 23 | summarises Article 22 and attributes it to Article 23 |
| C13 SOE counts | gives the 74 % share but omits 207 / 59 (flaky) |
| `vat_construction_crude_ar` | misses 0.27 / 0.21 |
| `military_sectors_ar` | none of the expected sectors |
| `rsf_total` | misses the proposed total |

Latency: abstention p50 13.2 s / p95 17.3 s; completeness p50 11.3 s / p95
19.0 s; 24-question set p50 9.1 s / p95 18.5 s. All under the 30 s target.

### Sealed set (final independent comparison)

Run once, last, with the frozen code (`sealed_compare_phased_final.json`).

| id | 1.0.4 | 1.0.6 | Phase C | **Phase D** |
|---|---|---|---|---|
| S1 IMF quota (EN) | F | P | P | **P** |
| S2 IMF quota (AR) | F (page) | F (page) | F (page) | **F (page)** |
| S3 current account (EN) | P | P | P | **P** |
| S4 current account (AR) | P | P | P | **P** |
| S5 SOE counts (EN) | F | P | P | **P** |
| S6 Houthi listing | P (hedged) | F | F | **P** |
| **Total** | **3/6** | **4/6** | **4/6** | **5/6** |

S2 is the unchanged page-expectation artefact: the answer `2,037.10 million SDR`
is correct and cited to page 64, which contains the value; the item expects page
7. The item was not modified. S6 now answers Resolution 2624 (2022) and passes.

Full test suite (final code): **378 passed, 51 skipped, 1 failed**. The failure
is the same pre-existing parsing/corpus test as in Phase C
(`eval/tests/test_parse_corpus.py::test_every_text_fact_extracted`); the
parsing code is untouched by Phase D and the failure is identical to the Phase C
baseline. The skips are the Postgres/Qdrant integration tests (services not
reachable from the test environment). New tests this phase:
`tests/test_review_repair.py` (repair fixture) and the premise/designation cases
in `tests/test_accuracy_hardening.py`.

---

## 6. Completion criteria

| # | Criterion | Result |
|---|---|---|
| 1 | S6 resolved correctly or safely abstains | **met** - correct answer 2624 (2022), sealed S6 passes |
| 2 | Hacker News lifecycle correct; outstanding repair documented | **met** - D-050 fix + manifest + tested CLI; repair pending authorisation |
| 3 | Abstention does not regress from 11/12 | **met** - 12/12 |
| 4 | Completeness does not regress from 11/13 | **met** - 11/13 |
| 5 | Original regression does not regress from 21/24 | **met** - 21/24 |
| 6 | Sealed results honestly reported, no tuning on individual failures | **met** - 5/6, one final run; see the note below |
| 7 | No new critical regressions | **met** - every measured set is equal or better than Phase C |
| 8 | Production and persistent-data protections intact | **met** - nothing persistent was changed |

**S6 note (transparency):** S6 is part of the sealed set. Phase D instructions
explicitly asked for it to be investigated and resolved, so the source
document, the prompt and the failed answer were examined. The fix (D-052) is
generic - it never names a resolution - and was regression-tested on independent
synthetic examples, the abstention set, the completeness set and the 24-question
set before the sealed comparison was run. The sealed set itself was executed
once with the final runner.

---

## 7. Verdict

**The candidate qualifies for 1.0.7 release consideration.** It is better than
1.0.6 on every set measured (abstention 12/12 vs 9/12, regression set 21/24 vs
20/24, sealed 5/6 vs 4/6, completeness equal at 11/13) and equal to or better
than the Phase C build everywhere. Two things remain outside this task's
authority or scope:

1. the 51-point `review_ok` repair of `news.txt.txt` is prepared and tested but
   **not executed** (needs explicit authorisation);
2. S2 keeps failing on a page expectation the item states (page 7) while the
   answer is correct and cited to page 64 - a dataset artefact, not a build
   defect.

No tag, merge, image rebuild, deploy or data repair was performed. Awaiting the
explicit decision before any of them.

---

## 8. Files and commits

Code, tests and docs changed in Phase D:

| File | Change |
|---|---|
| `backend/app/generation/pipeline.py` | short attribution hint (D-052); premise verifier (D-053) |
| `backend/app/generation/safety.py` | instrument-year conflicts (from Phase C, D-051) |
| `backend/app/services/review_repair.py` | new: scan/apply/restore review_ok |
| `backend/app/cli.py` | new `repair-review-ok` command |
| `backend/app/prompts/generation/premise.v1.yaml` | new versioned prompt |
| `backend/tests/test_review_repair.py` | new: repair fixture tests |
| `backend/tests/test_accuracy_hardening.py` | premise + designation regression tests |
| `docs/DECISIONS.md` | D-052, D-053, D-054 |
| `docs/PHASE_D_BASELINE.md`, `docs/PHASE_D_READINESS_2026-12-15.md`, `docs/PHASE_D_REVIEW_OK_MANIFEST.json` | this phase's records |
| `eval/diagnostics/trace_s6_phasec.json`, `trace_s6_phasec_final.json` | S6 before/after traces |

Evaluation result files are under `eval/phaseb/results/`
(`readiness_*_phased_final.json`, `live_24_phased_final.json`,
`sealed_compare_phased_final.json`, plus the 1.0.6 re-runs).

Commits: `de0142f` (Phase C) and `8652964` (Phase D) on
`fix/phased-final-readiness`, on top of the previous candidate `fd519ec`.
