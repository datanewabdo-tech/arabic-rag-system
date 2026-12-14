# Phase B — Evaluation report

Date: 2026-12-14. Model: Qwen3-8B-AWQ, thinking disabled, RTX 4070 Ti. All numbers
come from saved results files in `eval/` (named per row). Every set is small: no
"100 % accuracy" claim is made anywhere.

## 1. Sets and their status

| Set | Items | Status |
|---|---|---|
| Original evaluation (`eval/live/dataset.jsonl`) | 22 answers + 2 probes | regression set |
| Held-out (`eval/heldout/dataset.jsonl`) | 9 questions × EN/AR = 18 | regression set (inspected during Phase B) |
| Phase-B development set (`eval/phaseb/dataset.jsonl`) | 10 | used during hardening |
| Sealed set v2 (`eval/phaseb/sealed_v2.jsonl`) | 6 | written after the fixes, run once per build |

## 2. Results per set

### Original evaluation (24 runs)

| Build | Passed | Answers | Probes | p50 | p95 |
|---|---|---|---|---|---|
| 1.0.6 (`eval/live/reports/final_1.0.6.json`) | 20/24 | 18/22 | 2/2 | 12.61 s | 20.11 s |
| Modified (`eval/live/reports/final_mod.json`) | 20/24 | 18/22 | 2/2 | 8.88 s | 17.36 s |

No regression. The latency difference is partly cache warming, so it is not evidence
of a speed-up.

### Held-out (18 runs)

| Build | Passed | English | Arabic | p50 | p95 |
|---|---|---|---|---|---|
| 1.0.6 (`heldout_1.0.6_final.json`) | 15/18 | 7/9 | 8/9 | 9.0 s | 12.62 s |
| Modified (`heldout_phaseb_exp6.json`) | **18/18** | 9/9 | 9/9 | 8.83 s | 16.62 s |

H04 (both languages) and H06 now pass; no held-out question regressed.

### Phase-B development set (10 runs, extra metrics)

| Metric | 1.0.6 | Modified |
|---|---|---|
| 1 Overall correctness | 0.70 | 0.70 |
| 2 Numerical accuracy | 1.00 | 1.00 |
| 3 Numerical attribution | 1.00 | 1.00 |
| 4 Citation correctness | 0.857 | 0.75 |
| 5 Page-reference correctness | 0.857 | 0.75 |
| 6 Answer completeness | 0.00 | 0.00 |
| 7 Arabic accuracy | 0.667 | 0.667 |
| 8 English accuracy | 0.714 | 0.714 |
| 9 Cross-lingual accuracy | 1.00 | 1.00 |
| 10 Correct abstention | 0.00 | 0.00 |
| 11 Unsupported confident answers | 1 | 1 |

Files: `eval/phaseb/results/phaseb_1.0.6.json`, `phaseb_modified.json`.
Notes: the citation drop is one item (N02 now answers instead of refusing, without the
expected page). Completeness is 0 because the only two items with phrase expectations
(N01/N02) failed. The abstention item (a 2040 projection) is answered confidently by
both builds.

### Sealed set v2 (6 runs, run once per build)

| Build | Passed | p50 | p95 |
|---|---|---|---|
| 1.0.6 | 4/6 | 11.16 s | 17.40 s |
| Modified | 4/6 | 10.66 s | 15.49 s |

No regression and no measurable gain on this small set. Remaining: the Arabic quota
question does not cite page 7, and the UN listing question misses 2624/2022.

## 3. Remaining failures

| Failure | Cause | Status |
|---|---|---|
| VAT Arabic → 0.62 % aggregate instead of 0.27 / 0.21 | page-34 table has fused cells; 0.62 % is a real page-32 total that the verifier accepts as covering both items | unresolved |
| Military sectors (Arabic) omits the sector list | Arabic generation detail, retrieval is correct | unresolved |
| RSF total: 49 % given, 1,000 SDR million missing | model answers from text, not the typed table | partial |
| GDP/inflation 2027/28: wrong column mapping | Table 8 merged header (13 values, 10 year columns) | unresolved (warned) |
| N01 (Phase-B set) | my question is ambiguous: several June-2024 ITs were missed | dataset flaw, not a system failure |
| N02 Arabic IT answer | wrong passage quoted | unresolved |
| N10 / S2 / S6 | confident 2040 figure; missing page; missing numbers | unresolved |

## 4. Latency

Single user: p50 8.9–12.6 s, p95 17.4–20.1 s across sets. Two simultaneous heavy
table questions: 33–41 s (measured during hardening). No load test beyond that.

## 5. Does the evidence justify preparing 1.0.7?

**Yes for a 1.0.7 candidate, with limited claims.** The case: no regressions on any
set, the held-out set improves from 15/18 to 18/18, H04/H06 root causes are fixed
generically, unreliable tables can no longer feed SQL, and the new sealed set shows
no regression. The limits: remaining numerical errors are dominated by the damaged
IMF table extraction (Task C could not recover it from text positions), the sealed
set did not improve, and the abstention case is still answered confidently. A 1.0.7
release is justified as an accuracy/stability increment, not as a claim that table
numerics are solved; the next release should target a table-structure model.
