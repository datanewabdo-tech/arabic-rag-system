# SSB basic-question fix - post-deployment tests

Ran against the deployed `rag-backend:1.0.19` with the production database and
models (authorized acceptance tests; the questions asked are stored as messages).

## 1. Required questions

| # | Question | Role | Result |
|---|---|---|---|
| 1 | Show all available SSB vessels | chat_user | **PASS** - deterministic inventory: 808 confirmed, 4 conflicts, 7 names with several identities, 463 name-only, 2 invalid; 8 datasets; paginated |
| 2 | اعرض جميع السفن المتاحة في SSB | chat_user | **PASS** - Arabic inventory with the same figures |
| 3 | ما أساليب الخداع البحري التي يعرضها التقرير؟ | chat_user | **PASS** - 9 deception methods, citing `houthi.ocr.areng.300dpi.pdf` pages 14, 15, 3 |

## 2. Additional checks

| Check | Result |
|---|---|
| Inventory figures vs source data | 808 + 4 = 812 identity components; 7 ambiguous names (15 candidates); 463 name-only rows; 8 structured datasets - all match the independently computed Phase 3.0/2.8 values (818 distinct MMSI = 816 valid + 2 invalid; 427 IMO = 412 valid + 15 invalid; 1,033 names = 782 identity + 251 name-only) |
| Pagination | "Show all available SSB vessels page 2" starts at a different identity (`mmsi:338619000`) and the page line reports the total (808, page 2 of 5) |
| Confirmed identities vs conflicts | the categories are separate and the conflict answer lists all four sides with both MMSI and the shared IMO, never merging |
| Source citations | the deception answer cites the actual report file and pages; the inventory cites `tracked-vessels.csv` |
| admin access | same inventory as chat_user (808 ...) |
| super_admin access | same inventory as chat_user |
| chat_user access | inventory and report answers as above |
| English-to-Arabic retrieval | the English deception variant returns `not found` - the known cross-lingual reranker limitation (documented, no threshold change) |
| API / worker / frontend / LLM health | all services healthy; `/api/health` 200 |
| Concurrent requests | two identical questions in parallel: both answered, **0** `IntegrityError`/duplicate-key errors (the `llm_cache` fix is active) |

## 3. Latency

Inventory questions answer in about 1 s (deterministic). The report question takes about 13-29 s (retrieval + generation). Two concurrent questions took about 24 s each.

## 4. Remaining issues

* The English variant of the deception question (cross-lingual retrieval).
* 49 observation documents `needs_review`.
* No production login credentials were available, so role checks used the real role rows through the CLI.
