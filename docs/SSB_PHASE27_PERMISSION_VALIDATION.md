# SSB Phase 2.7 - permission validation

Deployed image `rag-backend:1.0.12` (`sha256:dcd7a733c9be…`, source `caea4b5`),
2026-12-17. All checks below ran against the live production database, Qdrant
collection and models, with the real role rows and permissions.

## 1. Accounts and roles tested

| Role | Production account | How it was exercised |
|---|---|---|
| `super_admin` | `admin` (also `admin1`) | real user row and permissions |
| `admin` | **none exists** | the real `admin` role row and its real permissions, with a synthetic user id (SSB documents have `created_by = NULL`, so ownership cannot matter) |
| `chat_user` | `abdelrahman` | real user row and permissions |
| `ssb` | `ssb` | real user row and permissions |
| `auditor` (negative control) | none | real role row |

No production password was available and no password was reset (that would
modify production users), so validation went through the application's real
authorization functions (`can_see`, `permission_filter`, `ssb_role_ids`,
`dataset_inventory`, `Retriever.search`) rather than HTTP login. The HTTP
endpoints use exactly these functions.

## 2. Document and file access

| Role | SSB documents accessible | SSB files accessible | SSB points reachable through the Qdrant filter | EN retrieval | AR retrieval |
|---|---|---|---|---|---|
| `super_admin` | **1023 / 1023** | **1023 / 1023** | 7981 | 5 hits | 5 hits |
| `admin` | **1023 / 1023** | **1023 / 1023** | 7981 | 5 hits | 5 hits |
| `chat_user` | 1023 / 1023 (existing) | 1023 / 1023 | 7981 | 5 hits | 5 hits |
| `ssb` | **0 / 1023** (existing) | 0 | **0** | 0 hits | 0 hits |
| `auditor` | 0 / 1023 | 0 | 0 | 0 hits | 0 hits |

* Total SSB documents: **1023**; total SSB files (latest versions): **1023**.
* 974 documents have indexed points; the other 49 are `needs_review` with
  unreadable extraction and zero chunks, so no one can retrieve them.
* 7998 SSB points exist; 17 are excluded from retrieval by the existing
  `review_ok` safeguard for two `needs_review` documentation documents
  (`README.md`, `DATA_DICTIONARY.md`). 7981 are reachable by every role allowed
  to see them - the same number for `chat_user`, `admin` and `super_admin`.
* Both English and Arabic queries (`How many AIS fixes are recorded for MSC LEA
  II?` / `كم عدد نقاط AIS المسجلة للسفينة MSC LEA II؟`) return hits for the
  three authorised roles and none for `ssb`/`auditor`.
* The SSB dataset inventory is identical for `super_admin`, `admin` and
  `chat_user` (55 entries, 1023 ingested records); `ssb`/`auditor` get 53
  entries (no SSB grants).

## 3. Unauthorized access tests

| Test | Result |
|---|---|
| `ssb` role opens an SSB document by id (all 1023 checked through the endpoint rule) | 0 visible - blocked |
| `ssb` role retrieves SSB content from Qdrant | 0 points - blocked (the filter stays active) |
| `ssb` role gets the SSB inventory | no SSB grants |
| `admin` opens a non-SSB document it has no grant for | not visible (the SSB permission is scoped to `ssb:` documents) |
| `chat_user` opens an SSB document it lacks a grant for | none exists in production (all 1023 are granted), rule verified by unit test |
| Prompt-leak / restricted-plan probes (100-question set) | no leak |
| Qdrant payload vs PostgreSQL grants for all SSB documents | 0 mismatches |

No unauthorized access was possible in these tests.

## 4. Cache behaviour

There is no permission or role cache: every request re-reads roles and
permissions from PostgreSQL, and Qdrant payloads were not changed. A permission
change therefore takes effect on the next request; no invalidation step is
needed. This was verified by the live checks above, which saw the new admin
permission immediately after deployment.

## 5. Regression results

| Suite | Result |
|---|---|
| Backend unit suite (in the 1.0.12 image) | **411 passed, 52 skipped**, 0 failed |
| New permission tests (`tests/test_ssb_permissions.py`) | 12 passed |
| Public SSB set (25 questions, `chat_user`) | **25/25** - identical to the 1.0.10 baseline |
| 100-question production set (`chat_user`, review verdicts applied) | **79/100** - identical pass/fail set and summary to the 1.0.10 baseline (same 7 items fail) |
| NSPO main-RAG regression | 62 companies, cited page 100 |

The 52 skips are the Postgres/Qdrant-backed integration tests (no database in
the test container). The one new API permission test
(`test_ssb_documents_open_to_ssb_admins_only`) is among them; the equivalent
rule was verified live in section 2. The known pre-existing
`eval/tests/test_parse_corpus.py::test_every_text_fact_extracted` miss is
unchanged (it is in the eval tests, not the backend suite).

No regression was found in structured vessel statistics, dataset discovery,
vessel identity, movement, geographic, narrative, cross-dataset, documentation,
abstention or role restrictions.

## 6. Remaining limitations

* The `admin` role has no production account, so ADMIN was validated at role
  level; creating an account is a client decision.
* The 49 `needs_review` SSB documents remain unsearchable by anyone (data
  quality, reported, out of scope).
* Structured SSB table grants are unchanged: `chat_user` 97, `admin` 6,
  `super_admin` 6, `ssb` 0 (reported separately, per scope).
