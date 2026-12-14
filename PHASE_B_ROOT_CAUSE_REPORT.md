# Phase B — Root-cause report (H04, H06)

Date: 2026-12-14. Build under diagnosis: `rag-backend:1.0.6` (Qwen3-8B-AWQ, thinking
disabled, RTX 4070 Ti). Traces: `eval/diagnostics/trace_h04.json`, `trace_h06.json`,
produced by `eval/diagnose_trace.py` (read-only: no rows written).

## Method

Every stage was captured: language, route, translation, dense-only and sparse-only
Qdrant queries (same permission filter as production), RRF, rerank, selected parents,
ranked tables, the measured context budget with per-source token counts, the exact
rendered prompt, the raw answer, and each post-check.

## H04 — "How many of the seventeen structural benchmarks had been met?"

| Stage | Evidence |
|---|---|
| Language | `en` |
| Route | **`table_calc`** |
| Translation | to Arabic (sparse branch) |
| Dense-only top | page 30 (0.534), page 30 (0.527), page 40 (0.526), page 29 (0.485) |
| Sparse-only top | **page 29 (19.92)**, page 30 (16.77), page 30 (16.22) |
| RRF | page 30 (0.75), page 29 (0.667), page 30 (0.667), page 8 (0.5) |
| Rerank | **page 29: 0.9706**, page 30: 0.7008, 0.601, 0.4197, page 40: 0.2109 |
| Parents | page 29 (2,720 chars), page 30 (4,121), page 40 (3,098) |
| Budget | overhead 767, sources budget 6,397, all three parents included (637 + 817 + 644 tokens) |
| Tables ranked | **page 89 score 3 (top)**, page 45 (2), page 90 (2), page 7 (1), page 74 (1) |
| Raw text answer | "The authorities met eight of the seventeen structural benchmarks [2]." |
| Final answer actually served | "The query result indicates that 1 structural benchmark was met [1]." |

**Root cause:** retrieval and text generation were correct; the failure is
**routing + table selection**. A counting question was classified `table_calc`; the
page-89 SOP table matched on generic terms; the SQL result was non-empty and contained
the question words, so the old usefulness check accepted it and the text evidence was
never used.

**General fix:** when the best text hit is very strong (rerank ≥ 0.8) and the best
table match is weak (≤ 3 question terms), answer from text. Tables offered to SQL
are limited to the top three (validator-enforced), and the SQL result must carry a
question term.

## H06 — "Why was the Green Lane customs benchmark not met?"

| Stage | Evidence |
|---|---|
| Route | `fact` |
| Rerank | **page 30: 0.9671**, page 39: 0.0846, page 30: 0.0477, page 28: 0.0148 |
| Parents | page 30 (4,121 chars), page 39 (4,920), page 28 (5,077) |
| Budget | overhead 741, budget 6,423, all included (817 + 1,081 + 1,027 tokens) |
| Context check | "automating risk-based" present, "whitelist" present |
| Raw answer | "The Green Lane customs benchmark was not met because some of the cargo in the \"green lane\" still requires a documentary check [1]." |

**Root cause:** **answer completeness at generation**. Both the reason and the
progress were in the context; the model returned only the minimal reason and no
verifier questioned it. Not retrieval, not truncation.

**General fix:** a completeness verifier for multi-part questions, plus a
deterministic rule (a "why did it fail" answer that omits progress stated next to the
reason is incomplete), one regeneration, and an extractive quote fallback when the
model still omits it.

## Result

H04 and H06 now pass, and the full regression set shows no regression
(see `PHASE_B_EVALUATION_REPORT.md`).
