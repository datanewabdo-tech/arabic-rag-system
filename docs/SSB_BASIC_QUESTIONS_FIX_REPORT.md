# Basic SSB questions - fix report

## 1. Changes made (branch `phase313-concurrency-and-arabic`)

| File | Change | Purpose |
|---|---|---|
| `backend/app/ssb/inventory.py` | `parse_request` recognises `all available (SSB) vessels/ships`, `show all ... vessels`, Arabic `جميع السفن`; `render(all_vessels)` returns the category summary, datasets examined and the paginated confirmed-identity list | route and answer the vessel inventory question |
| `backend/app/generation/pipeline.py` | route gate: if the router says `fact`/`metadata` but the real inventory parser recognises the question, route to `table_calc` | deterministic layer first |
| `backend/tests/test_ssb_inventory.py` | tests: both languages recognised; all-vessel rendering; empty inventory | regression |
| `eval/phase313/basic_questions.jsonl` | 9-question regression set incl. the exact two questions | evaluation |

No model, embedding, reranker, threshold, permission, chunking or Qdrant change.
No separate SSB chatbot, no agent, no graph.

## 2. Results for the two original questions

| Question | Before | After |
|---|---|---|
| `Show all available SSB vessels` | metadata document list (5 vessels) | deterministic inventory: 808 confirmed, 4 conflicts, 7 ambiguous names, 463 name-only, 2 invalid; 8 datasets; `Showing 1-200 of 808 (page 1 of 5)`; source `tracked-vessels.csv` |
| `ما أساليب الخداع البحري التي يعرضها التقرير؟` | (error at the reported time: LLM connection; then answer) | Arabic answer citing `houthi.ocr.areng.300dpi.pdf` pages 14/15/3 |

Both original questions now pass with source-grounded answers.

## 3. Tests

| Test | Result |
|---|---|
| Backend unit suite | **550 passed, 57 skipped** |
| 25-question public SSB set | **25/25** |
| 36-question vessel inventory | **36/36** |
| `eval/phase313/basic_questions.jsonl` (9) | **8/9** - the English deception variant fails (cross-lingual retrieval), documented |
| The exact vessel inventory question | passes (deterministic inventory) |
| The exact deception question | passes (cites the real report) |

## 4. Not fixed (documented)

* The English deception variant: cross-lingual reranker calibration - deferred
  by the no-threshold-change restriction.
* The transient LLM connection outage: operational, not an application defect.
* The noisy vessel names in the source tables: preserved, not repaired.

## 5. Deployment

Not deployed. A separate authorization is required.
