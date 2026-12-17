# super_admin SSB structured-dataset access - permission grant report

Date: 2026-12-17. One targeted production SQL change; everything else was
verified unchanged.

## 1. Database and environment

| Item | Value |
|---|---|
| Target | Production PostgreSQL `rag` on `rag-prod-postgres-1` (host `postgres`, port 5432), the database used by the running deployment |
| Backend | `rag-backend:1.0.12` (`sha256:dcd7a733c9be…`) - unchanged |
| DB revision | `5d2c9a7b41e0` - unchanged (no migration) |
| Environment | production (`APP_ENV=production`) |

## 2. Permission schema discovered

* `roles(id serial PK, name unique, description)`
* `permissions(id, name unique, description)`
* `role_permissions(role_id FK, permission_id FK)` - what a role may do
* `document_roles(document_id FK -> documents ON DELETE CASCADE, role_id FK -> roles ON DELETE CASCADE, PRIMARY KEY (document_id, role_id))` - which roles may see a document
* No table-level ACL exists: a `TableRecord` (`tables` table) is protected by the `document_roles` of its document. `load_ssb_tables()` and `permitted_tables()` both join `document_roles` on the caller's role ids.

Therefore "access to an SSB structured dataset" can only be granted through
`document_roles` on its `ssb:table:*` document. `role_permissions` is not
involved, and the Phase 2.7 `view_all_ssb_documents` permission row was left
untouched.

Role ids: super_admin 1, admin 2, uploader 3, chat_user 4, auditor 5, ssb 6.

## 3. The eight SSB structured datasets

| Dataset | Document id | Grants before |
|---|---|---|
| `ssb:table:ais-contacts` | `b0aaa761-f23f-4d22-a819-657e16040dc0` | chat_user |
| `ssb:table:area-contacts` | `f37f2509-4316-4b4c-87fc-1c7aaf9fb5b9` | chat_user |
| `ssb:table:fixes` | `5d550914-82c3-448a-a345-46619d6ff127` | chat_user |
| `ssb:table:map-events` | `35e6ab3c-b5a6-4127-9eb7-9f4348a9e19b` | admin, chat_user, super_admin |
| `ssb:table:screening-state` | `12f16814-6e98-4de8-8970-37e8c8847451` | chat_user |
| `ssb:table:ship-sightings` | `9beb650c-d3c8-4966-938d-f9586c71d334` | admin, chat_user, super_admin |
| `ssb:table:tracked-vessels` | `fc2d6ab9-63cd-416e-ab85-277fbb6a52ee` | chat_user |
| `ssb:table:vessel-events` | `7a6e661d-19d7-4f0c-aafa-0c2139a2b97a` | chat_user |

`super_admin` had 2 of 8; the missing 6 are listed above.

## 4. Exact SQL executed

```sql
BEGIN;
INSERT INTO document_roles (document_id, role_id)
SELECT d.id, r.id
FROM documents d
JOIN roles r ON r.name = 'super_admin'
WHERE d.document_key IN (
        'ssb:table:ais-contacts', 'ssb:table:area-contacts',
        'ssb:table:fixes', 'ssb:table:map-events',
        'ssb:table:screening-state', 'ssb:table:ship-sightings',
        'ssb:table:tracked-vessels', 'ssb:table:vessel-events'
    )
    AND d.deleted_at IS NULL
    AND NOT EXISTS (
        SELECT 1 FROM document_roles dr
        WHERE dr.document_id = d.id AND dr.role_id = r.id
    );
COMMIT;
```

It was executed inside a `DO` block with these guards (all passed):

* `ROW_COUNT` of the insert must be exactly **6**;
* the symmetric difference between `document_roles` before and after must be
  exactly those **6** rows (nothing else added or removed);
* no new row may belong to a role other than `super_admin`;
* `super_admin` must end with exactly **8** rows on the eight table documents.

A preview transaction (`INSERT` then `ROLLBACK`, `INSERT 0 6`) was run first:
super_admin on all 8 table documents, other roles unchanged.

## 5. Backup

`D:\backups\super-admin-ssb-tables-20261217-162112` (SHA256SUMS included):

| File | Content |
|---|---|
| `postgres.dump` | full `pg_dump -Fc` of the production database (9.7 MB) |
| `document_roles_ssb_tables_before.csv` | every grant on the 8 table documents before the change |
| `ssb_docs_per_role_before.csv` | SSB documents per role before |
| `grant_preview.sql`, `grant_executed.sql` | the exact SQL |
| `permission_audit_after.json` | post-change audit |

Restore if needed: `pg_restore` the dump, or delete the 6 rows added
(`document_roles` for role 1 on the six documents).

## 6. Before and after

Document-level grants (`document_roles`, SSB documents only):

| Role | Before | After | Change |
|---|---|---|---|
| super_admin | 6 | 12 | +6 (the missing table documents) |
| admin | 6 | 6 | none |
| chat_user | 1023 | 1023 | none |
| ssb | 0 | 0 | none |
| auditor | 0 | 0 | none |
| uploader | 0 | 0 | none |

SSB table records reachable through `document_roles` (SSB documents, latest
versions): super_admin **6 -> 12**, admin 6, chat_user 97, ssb 0, auditor 0.

Effective document/file access is unchanged: super_admin already had all 1023
SSB documents through the Phase 2.7 `view_all_ssb_documents` permission (the
audit still reports 1023 accessible). The permission row itself was not
modified.

`document_roles` total rows: 1081 -> 1087 (+6 only).

## 7. Verification through the application

Run with the caller's raw role ids (no `ssb_role_ids` expansion):

| Role | `load_ssb_tables()` | SSB `permitted_tables` records |
|---|---|---|
| super_admin | **events 376, fixes 8250, sightings 462, vessels 24** (all 4 mapped datasets) | 12 |
| admin | sightings 462 | 6 |
| chat_user | events 376, fixes 8250, sightings 462, vessels 24 | 97 |
| ssb | none | 0 |
| auditor | none | 0 |

So the application's own `permitted_tables` logic recognises the new grants:
super_admin can now read all eight SSB structured table documents (and
`load_ssb_tables` returns every dataset it maps). Other roles are unchanged.

## 8. Qdrant note (payloads deliberately not changed)

The Qdrant `allowed_role_ids` payload still lists only `chat_user` for the six
documents (the task forbids changing Qdrant payloads). The audit now reports 6
documents whose PostgreSQL grants are a superset of the payload
(`db [1,4]` vs `payload [4]`). Retrieval is unaffected: super_admin's effective
retrieval principal already includes `chat_user` through the Phase 2.7
permission. If the client later wants the payload to mirror the grants exactly,
a payload sync (`QdrantIndex.set_roles`) is a separate, small task.

## 9. What was not changed

No application source code, no Docker image (production stays
`rag-backend:1.0.12`), no migration, no Qdrant data, no role definition, no
`role_permissions` row, no document/file permission other than the six
document-role rows above, and no non-SSB document. No service was restarted and
no ingestion ran.
