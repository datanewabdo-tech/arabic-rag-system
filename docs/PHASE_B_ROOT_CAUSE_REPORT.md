# Phase B — Root-cause report: H04 and H06

Date: 2026-12-14. Build under diagnosis: `rag-backend:1.0.6` (Qwen3-8B-AWQ, thinking
disabled, RTX 4070 Ti). Method: the production retrieval and generation components
driven stage by stage by `eval/diagnose_trace.py`; the full traces are saved as
`eval/diagnostics/trace_h04.json` and `eval/diagnostics/trace_h06.json`. Nothing was
written to the database, the index or the documents.

## H04 — "How many of the seventeen structural benchmarks had been met?"

### Trace

| Stage | Value |
|---|---|
| 1. Question | How many of the seventeen structural benchmarks had been met? |
| 2. Language | `en` (code detection) |
| 3. Classification | `table_calc` (router v2: "how many" over a table) |
| 4. Rewriting / translation | no history (standalone = question); translated to Arabic for the sparse branch (cross-lingual expansion is on for every query) |
| 5. Dense retrieval (bge-m3) | top: page 30 (0.534), page 30 (0.527), page 40 (0.526), page 30 (0.496), **page 29 (0.485)** |
| 6. Sparse retrieval (BM25) | **page 29 (19.92)**, page 30 (16.77), page 30 (16.22), page 30 (15.01), page 40 (13.47) |
| 7. RRF fusion | page 30 (0.75), page 29 (0.667), page 30 (0.667), page 8 (0.5), page 40 (0.417) |
| 8. Reranker | **page 29: 0.9706**, page 30: 0.7008, page 30: 0.601, page 30: 0.4197, page 40: 0.2109 |
| 9. Parent chunks | page 29 (2,720 chars), page 30 (4,121), page 40 (3,098) |
| 10. Tables ranked | **page 89 score 3 (top)**, page 45 score 2, page 90 score 2, page 7 score 1, page 74 score 1 |
| 11. Context | overhead 767 tokens, source budget 6,397, all 3 parents included (637 + 817 + 644 tokens) |
| 12. Prompt | answer_en v5, 3 numbered passages, no truncation |
| 13. Raw answer (text path) | "The authorities met eight of the seventeen structural benchmarks [2]." |
| 14. Post-processing | no language/script/number change |
| 15. Final answer (text path) | correct, cites page 30 |
| 15'. Final answer actually served | "The query result indicates that 1 structural benchmark was met [1]." citing page 89 |

### Root cause

The retrieval stage was correct: the answering passage (page 29, "The authorities met
eight of the seventeen structural benchmarks (MEFP, Table 2)") was rank 1 after
reranking (0.9706) and was fully present in the context. The failure is in
**routing + table selection**:

1. The router classified a counting question as `table_calc`.
2. The table ranker matched the page-89 SOP table with score 3 (generic terms such as
   "structural" / "benchmark" appear in its schema), and the SQL model was free to
   choose among eight schemas.
3. The SQL result ("1 structural benchmark") passed the old usefulness check because it
   contained the question's terms, so no fallback to text was attempted.

It is not a query-rewriting, retrieval, reranking or prompt problem, and the
post-generation checks did not fail: they validate numbers against the cited SQL
result, which is internally consistent.

### General fix (not question-specific)

When `table_calc` is chosen but the best text hit is very strong (rerank ≥ 0.8) and the
best table match is weak (≤ 3 question terms), answer from text instead of SQL. The
table list is also cut to the top three, so the SQL validator rejects a query against
any other table.

## H06 — "Why was the Green Lane customs benchmark not met?"

### Trace

| Stage | Value |
|---|---|
| 1. Question | Why was the Green Lane customs benchmark not met? |
| 2. Language | `en` |
| 3. Classification | `fact` |
| 4. Rewriting / translation | none (standalone); translated for the sparse branch |
| 5. Dense retrieval | page 30 (0.571), page 28 (0.442), page 19 (0.437), page 29 (0.425) |
| 8. Reranker | **page 30: 0.9671**, page 39: 0.0846, page 30: 0.0477, page 39: 0.0285 |
| 9. Parent chunks | page 30 (4,121 chars), page 39 (4,920), page 28 (5,077) |
| 11. Context | overhead 741, budget 6,423, all 3 parents (817 + 1,081 + 1,027 tokens) |
| 12. Prompt | answer_en v5 |
| 13. Raw answer | "The Green Lane customs benchmark was not met because some of the cargo in the \"green lane\" still requires a documentary check [1]." |
| 14. Post-processing | no change (no completeness check existed) |
| 15. Final | same |

### Root cause

**Answer completeness at generation.** The page-30 parent contains the whole sentence,
including "the customs authority has made firm progress in automating risk-based
selection of control channels and increased the number of whitelisted companies"
(verified: both phrases are in the formatted context). The model produced the minimal
reason and no verifier questioned it. It is not retrieval, context construction or
truncation.

### General fix

A completeness verifier (`completeness.v1` prompt) runs on multi-part questions. It
lists the requested components, plus a deterministic rule: a "why did X fail" answer
that omits progress stated next to the reason is incomplete. One regeneration is
allowed; when the model still omits it, the source sentence is quoted with its
citation ("The report adds: ... [n]").

## Result after the fixes

Both questions pass on the final build, and the full regression sets show no
regression (see `PHASE_B_EVALUATION_REPORT.md`).
