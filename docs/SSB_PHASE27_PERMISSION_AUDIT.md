# SSB Phase 2.7 - permission audit (read-only investigation)

Date: 2026-12-17. Environment: production stack `rag-prod`, image
`rag-backend:1.0.10`. No code, database row, Qdrant payload or service was
modified during this investigation.

## 1. Existing authorization architecture

| Layer | Mechanism |
|---|---|
| Authentication | Username/password (argon2), JWT access token + refresh session (`auth_sessions`, `refresh_tokens`) |
| Permissions | `permissions` rows; `role_permissions` grants them to roles; `user_roles` assigns roles to users. `CurrentUser.can(name)` is the union over the user's roles (`app/api/deps.py`, `app/services/rbac.py`) |
| Role hierarchy / organisation scoping | **None exists**: roles are a flat set, there are no organisations or inheritance |
| Document visibility | `document_roles(document_id, role_id)`. Every chunk carries the document's role ids in its Qdrant payload `allowed_role_ids`, plus `is_latest`, `corpus`, `review_ok` |
| Retrieval | `permission_filter(role_ids, ...)` always adds `allowed_role_ids ∩ user roles` and `is_latest=true` inside the Qdrant query (`app/retrieval/search.py`) |
| Structured SSB tables | `load_ssb_tables` and `permitted_tables` join `document_roles` on the user's role ids |
| File/document endpoints | `can_see(cu, doc)` = `view_all_documents_admin` **or** uploader **or** `doc.roles ∩ user roles` (`app/api/documents.py`); original download, unit image, render image and locate all go through it |
| Caching | No permission or role cache. Roles and permissions are read from PostgreSQL on every request; only LLM/embedding results are cached. The Qdrant payload is the persisted copy of the role grants |

## 2. Observed state (independently verified)

From `eval/ssb/phase27_permission_audit.py` against the live database and Qdrant:

| Fact | Value |
|---|---|
| SSB documents (`ssb:%`, not deleted) | **1023** |
| SSB versions (files) | **1023** (one latest version per document) |
| SSB documents with Qdrant points | 974 |
| SSB documents without points | 49 - all `needs_review`, unreadable extraction, 0 chunks (data quality, not permissions) |
| Qdrant points of SSB documents | 7998 |
| SSB points whose `allowed_role_ids` differ from the document's PostgreSQL grants | **0** |

Role grants on the 1023 SSB documents:

| Role | Granted documents | Structured tables | Notes |
|---|---|---|---|
| `chat_user` | **1023** | **97** | The default document role used at ingestion |
| `admin` | 6 | 6 | 6 SSB table documents explicitly shared later |
| `super_admin` | 6 | 6 | same 6 documents |
| `ssb` | 0 | 0 | no document grant |
| `uploader`, `auditor` | 0 | 0 | |

Document role sets: 1017 documents = `{chat_user}`, 6 documents =
`{admin, chat_user, super_admin}`. Every SSB document has `created_by = NULL`.

Accounts (production): `abdelrahman` = chat_user, `admin` = super_admin,
`admin1` = super_admin, `ssb` = ssb. **No user holds the `admin` role.**
`super_admin` has every permission; `admin` has seven (none of them document
related); `ssb` has upload/update/delete/visibility/settings/chat.

## 3. Exact root cause

Two independent causes combine:

1. **Data-level (the 6 vs 1023 difference).** SSB ingestion gives every
   document `DEFAULT_DOCUMENT_ROLES` (`chat_user` in production,
   `app/ssb/ingest.py` line 167). Nothing grants administrative roles, and
   there is no role hierarchy that would include them. Six SSB table
   documents were later shared with `admin` and `super_admin` explicitly
   (that is exactly the "6 documents each"). Qdrant payloads mirror these
   grants, so retrieval filters the same way.

2. **Authorization inconsistency (why even SUPER_ADMIN does not see the
   rest).** `super_admin` holds `view_all_documents_admin`, but only the
   documents API honours it (`can_see`, `list_documents`). Retrieval, the SSB
   structured queries and table SQL filter strictly by
   `allowed_role_ids ∩ role_ids`, so the permission has no effect there.
   `admin` does not hold that permission at all. The `ssb` role has neither
   grants nor the permission.

No permission cache is stale, no organisation scope is involved, and there is
no Qdrant filtering defect: the filter correctly enforces the grants that
exist. The defect is that administrative access was never expressed in the
grant model or in the retrieval/SSB layers.

## 4. Correction (smallest safe change)

* Add one scoped permission, **`view_all_ssb_documents`**, to the existing
  RBAC (`PERMISSIONS`), seeded to `admin` and `super_admin`
  (`SEED_ROLES`). `super_admin` also keeps `view_all_documents_admin`.
* Add `ssb_role_ids(session, role_ids)` in `app/services/rbac.py`: for a user
  whose roles hold `view_all_ssb_documents` (or `view_all_documents_admin`)
  it returns the user's roles plus every role that appears on an SSB
  document; otherwise it returns the roles unchanged.
* Use it where SSB visibility is decided, keeping every filter active:
  - Qdrant retrieval of the SSB corpus (`Retriever.search`, `corpus == ssb` only),
  - the SSB document inventory (`dataset_inventory`),
  - document/file endpoints and the document list (`can_see`, for `ssb:` documents only).
* Do **not** touch `document_roles`, Qdrant payloads, the main corpus, the
  structured SSB table grants (`load_ssb_tables`, `permitted_tables`), or
  other application data.

Why it works: the Qdrant filter stays enabled, but an administrative user's
effective role set now contains every role present on SSB documents, so every
SSB point and document row matches. Non-SSB documents are unaffected because
the expansion is only applied to the SSB corpus / `ssb:` documents. No
re-ingestion is needed and no cache has to be invalidated (none exists).

## 5. Limitations and open items

* No production account holds the `admin` role, so ADMIN is validated at role
  level (real role row and permissions) and documented; creating a production
  user is a separate client decision.
* 49 SSB documents are `needs_review` with no searchable chunks; they remain
  accessible as files but cannot be retrieved by anyone.
* Structured SSB table grants remain 97 for `chat_user`, 6 for
  `admin`/`super_admin`, 0 for `ssb`. This is a separate inconsistency, reported
  and deliberately left unchanged per the task scope.
* No organisation-level permissions exist to correct.
