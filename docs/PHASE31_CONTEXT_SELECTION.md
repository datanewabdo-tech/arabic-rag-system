# Phase 3.1 - context selection and truncation transparency

## 1. Inspected mechanism (unchanged parts)

* `Retriever._expand`: child hits -> parent sections by `parent_id`,
  de-duplicated in rank order, child text used when a parent is missing.
  Verified integrity: 9,003 children, all with a parent in the same version,
  0 orphans, 3,078 parents all with children.
* `_format_sources` (`app/generation/pipeline.py`): de-duplicates identical
  passages, gives every source a fair share of the token budget in rank order,
  redistributes leftovers, keeps segments that share terms with the question,
  never cuts mid-sentence and drops a source that does not fit. Returns the
  formatted text and the included sources, renumbered.
* Budget: 8,192 model context minus the output allowance, the measured prompt
  overhead and a 128-token safety margin; three attempts, then it drops the
  least relevant source.
* Summary route: first document only, up to 5 sections. Compare route: at most
  2 sections per document, up to 5 documents.

Measured in the Phase 3.0 baseline: section text per retrieval call p50 10,263
chars, p95 25,622, max 30,068; 0 overflow retries. The same in the Phase 3.1
candidate (max 30,068 chars).

## 2. Changes in this phase

1. **Per-document diversity for ordinary answers.** When more than 6 sections
   were selected, `_diverse(sections, per_doc=4, docs=8)` caps one document at 4
   sections while preserving rank order. Compare and summary keep their
   existing rules.
2. **Explicit truncation note.** If `_format_sources` includes fewer distinct
   sources than it was given, the answer ends with:
   "Note: the answer uses N of M retrieved sources; the rest were dropped to
   fit the context limit." (Arabic equivalent.)

No change to chunking, overlap, embeddings or Qdrant.

## 3. Verification

* Unit suite: 505 passed / 52 skipped.
* In the 100-question candidate run the truncation note was emitted for **0**
  questions: at the current corpus and answer sizes the token budget was not
  the binding constraint (largest context 30,068 chars). The note is therefore
  exercised by code path only, not by production data - stated honestly rather
  than claimed as tested in the field.
* The diversity cap changed no question's pass/fail in the 100-question run
  (the four questions whose route changed are explained by routing, not by
  section selection).

## 4. Remaining limitations

* The summary route still uses the first retrieved document only; a request to
  "summarise the reports" can miss other relevant documents.
* Truncation by segment selection inside a source (some segments of a kept
  source omitted) is not reported, only whole dropped sources.
* The budget is measured per prompt with the real tokenizer, but the excluded
  segments are not listed for the user or the audit log.
