# Phase B — Implementation report

Date: 2026-12-14. Branch: `fix/accuracy-hardening`. Nothing was deployed, tagged or
re-ingested; the 1.0.6 image was not modified. All changes are in the repository and
were exercised in-process against the production model and corpus.

## Files changed

| File | Change |
|---|---|
| `backend/app/generation/pipeline.py` | relevance-aware context packing; overflow retry; table-selection policy; per-sentence numeric checks; completeness verifier; citation re-attachment; small-talk routing; quality annotation; prompt v5 |
| `backend/app/generation/safety.py` | sign-aware numbers; per-sentence support with row attribution (`misattributed`, `ambiguous`, `period`, `period_row`, `unreliable`); table-row coverage; shared `stem` |
| `backend/app/generation/table_sql.py` | `PermittedTable.structure_score`; `permitted_tables(..., include_unreliable)`; structural exclusion |
| `backend/app/tables/extract.py` | robust `parse_number`; `structure_flags`, `structure_score`; warning in `schema_description` |
| `backend/app/evaluation/numbermatch.py` | **new** evaluation matcher (formatting tolerance, no false matches, number words, phrase stems) |
| `backend/app/prompts/generation/completeness.v1.yaml` | **new** completeness prompt |
| `backend/app/prompts/generation/answer_ar.v5.yaml` | `{task}` moved into the system block (it was in the user block, so the task/reminder text was never rendered) |
| `backend/tests/test_accuracy_hardening.py` | regression tests for every change |
| `backend/tests/test_numbermatch.py` | **new** matcher tests (decimals, %, units, negatives, ranges, embedded numbers, words) |
| `eval/diagnose_trace.py` | **new** stage-by-stage trace |
| `eval/table_recovery.py` | **new** position-aware extraction experiment |
| `eval/heldout/*`, `eval/phaseb/*` | evaluation sets, runners, results |

## Technical changes and why

1. **Context packing** (`_format_sources`): parents de-duplicated; whole sentences and
   whole table rows only; fair share with leftovers; segments sharing terms with the
   question are preferred inside each source. Reason: head truncation cut answering
   sentences, and the relevance order inside a long parent was lost.
2. **Overflow retry** (`_generate`): the measured budget is exact, and a context-length
   error drops the lowest-ranked source and retries (max 2). Reason: 5 stored HTTP 400s.
3. **Table policy** (`_table_calc`): rank tables by question terms (columns, values,
   page, sheet); offer and execute only the top 3; if the top match is structurally
   unreliable, the question is unrelated, or the SQL result is empty/all-NULL/term-less,
   fall back to text. Strong text evidence (rerank ≥ 0.8) beats a weak table match (≤ 3).
   Reason: H04 and the earlier military-owned failure were valid SQL over the wrong table.
4. **Structural table quality** (`extract.py`): flags for merged year headers, year
   order, placeholders, fused header/value and collapsed rows; score < 0.6 excluded from
   SQL. Reason: pages 34/50–61/65 were "1.000 quality" while unusable.
5. **Numeric attribution** (`safety.py`): each sentence's numbers are checked against the
   passages it cites; a number belonging to a different row than the one the sentence
   names is `misattributed`; a year that does not share a row with the value is
   `period_row`; numbers supported only by unreliable tables are `unreliable`. The
   translated question is used for row matching, which makes the check work across
   languages. Sign awareness prevents `-42` from matching `42`.
6. **Completeness** (`_completeness_check`): one JSON verifier call for multi-part
   questions, a deterministic progress rule for "why did it fail" answers, one
   regeneration, and an extractive quote fallback. Reason: H06.
7. **Citation re-attachment** (`_finish`): if a sentence cites a passage that does not
   support it while another does, the marker moves to the supporter. Reason: H09's
   correct sentence was cited to the wrong source number.
8. **needs_review exclusion** and the **cross-lingual floor** were implemented in the
   preceding hardening and are unchanged here.

## Tests added

- Context: de-duplication/renumbering, no mid-sentence cut, skip-if-not-fit, injection
  text kept inside `<passage>`.
- Budget: conservative estimate on dense numbers; overflow drops a source and retries;
  a non-context error does not retry.
- Tables: `parse_number` formats; structural flags (merged years, clean table,
  collapsed rows); `detect_tables` marks the unreliable grid.
- Selection: question-term ranking, page reference, SQL usefulness.
- Numerics: misattribution, period mismatch, row-period mismatch, dropped row values,
  caption rows ignored.
- Matcher: 15 `present` cases and 4 `phrase_present` cases.
- Prompts: pinned versions exist; v5 treats passages as untrusted.
- Settings: concurrency defaults for two users.

29 tests in `test_accuracy_hardening.py` + 19 in `test_numbermatch.py`.

## Known limitations

- The position-aware table reconstruction did not recover the damaged IMF tables (see
  `PHASE_B_TABLE_RECOVERY_REPORT.md`); a table-structure model is needed.
- Row coverage is weaker for cross-lingual questions whose translated terms do not
  match the row labels.
- The completeness verifier costs one extra LLM call on multi-part questions.
- The VAT Arabic case still returns the real aggregate 0.62 % from page 32 instead of
  the two per-item values; the verifier accepts the aggregate as covering both items.
- Arabic long answers can still omit details that the English answer gives.
