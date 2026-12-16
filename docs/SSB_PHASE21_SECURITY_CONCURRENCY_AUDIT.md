# SSB Phase 2.1 - security and concurrency audit

Read-only review of the permission implementation and of the concurrency
evidence. No roles, permissions or production configuration were changed.

## 1. Permission implementation (code review)

| Path | Control |
|---|---|
| Vector retrieval | `permission_filter(role_ids, ...)` builds `is_latest=true` AND `allowed_role_ids ∩ user roles` AND `review_ok` (or absent) AND the optional corpus condition - all inside the Qdrant query (`app/retrieval/search.py`). No post-filtering. |
| No roles | `Retriever.search` returns "not found" immediately when `role_ids` is empty - never "no filter". |
| Structured SQL | `load_ssb_tables` joins `DocumentRole` and filters `DocumentRole.role_id.in_(roles)`; `permitted_tables`/`run_sql` only expose whitelisted views. |
| `needs_review` | Excluded by `review_ok` unless `RETRIEVAL_INCLUDE_NEEDS_REVIEW=true`; the TARANIS documents are excluded (probe passes). |
| Trashed documents | `Document.deleted_at IS NULL` in the table query; Qdrant roles are emptied on trash. |
| Citations | `SourceRef`s come only from retrieved/permitted sources; `_finish` drops citation numbers that are not provided sources. |

## 2. Live permission probes (executed)

`tmp_ssb_permissions.py` in the api container, against the pilot corpus:

```
chat_user:    tables=['events', 'fixes', 'vessels'] answer=Number of AIS fixes: 1102
no roles:     tables=[] answer=None
unknown role: tables=[] answer=None
```

The vector probes from the 24-question set also pass:
`permission_probe_unknown_role leaked=[]` and `needs_review_probe leaked=[]`
(Qdrant, keyword, structured and citation paths all use the same filter).

Conclusion: **no bypass found**; `corpus=ssb` is a routing tag, never a
permission.

## 3. Concurrency

### What was tested

* Two concurrent CLI processes (`app.cli ask`) in the Phase 1 pilot:
  both answered (pipeline totals 8.6 s and 25.1 s). This measures resource
  contention, **not** request isolation: separate processes share no request
  state.

### Authenticated concurrent HTTP isolation - NOT TESTED

What is missing:

1. **Credentials**: the user passwords are stored as hashes; no plaintext
   credential is available to the audit. Creating a test user would be a
   production data write (prohibited in this phase).
2. **An isolated environment**: the integration tests that would provide a
   disposable database/Qdrant are skipped in this environment (services not
   reachable from the test host). Running two authenticated users against the
   production stack would also write conversations/messages to production data.

### Code-level analysis (inference, not a test)

* The API handles requests independently; retrieval has no module-level mutable
  state per user.
* The LLM cache key is `sha256(model_label | prompt name | prompt version |
  sha256(values))` (`app/ingestion/enrich.py`). `values` contains the rendered
  sources and question - and the sources are already permission-filtered
  before the prompt exists. A cache hit therefore requires an identical,
  already-permitted prompt; it cannot return another user's documents.
* The tokenizer cache is per client instance and keyed by text only.

This analysis supports isolation but does not replace an authenticated
two-user test. Recommendation: when an isolated environment or a temporary
test user is authorised, run two concurrent authenticated requests with
different roles and verify that each response's sources are within that user's
documents, that no error body contains foreign content, and that cached
answers are identical only for identical permitted prompts.

## 4. Findings

| Item | Status |
|---|---|
| `chat_user` access to authorized SSB content | PASS (live) |
| Unauthorized/unknown role denied | PASS (live) |
| `needs_review` excluded | PASS (probe) |
| Existing permissions unchanged | PASS (no role/permission writes) |
| Authenticated concurrent HTTP isolation | **NOT TESTED** (no credentials, no isolated environment) |
