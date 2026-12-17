# SSB Phase 2.7 - deployment report

## 1. Version and commit

| Item | Value |
|---|---|
| Final image | **`rag-backend:1.0.12`** |
| Image ID | **`sha256:dcd7a733c9be0bae38351a1649074ee785370c79607f8e0c91eea88f1eaa6fa8`** |
| Source commit | **`caea4b5`** (`SSB Phase 2.7: count each SSB document once in the dataset inventory`) |
| Previous commit in the release | `06e66e0` (scoped permission), deployed as `rag-backend:1.0.11` (`3f197b8bf968…`) |
| Build | `docker build --build-arg TORCH_FLAVOR=cu132 -t rag-backend:1.0.12 backend/` |
| Torch | 2.15.0+cu132 |

The image was validated before deployment: torch flavour, SSB modules, no
sample data, **411 passed / 52 skipped** unit tests.

## 2. Deployment

* Only `RAG_BACKEND_IMAGE` in `.env` changed (1.0.10 -> 1.0.11 -> 1.0.12).
* `docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker`,
  then `restart frontend` (nginx caches the upstream IP).
* The `migrate` service ran `db-upgrade` (no-op, database at `5d2c9a7b41e0`)
  and the idempotent `seed-rbac`, which inserted the new permission
  `view_all_ssb_documents` and granted it to `admin` and `super_admin` only.
  It exited 0. No migration file was added.
* api and worker both run the same image ID; api healthy, frontend healthy,
  `https://localhost/api/health` returns 200.

## 3. Permission state

| Role | SSB documents accessible before | after | Structured tables (unchanged) |
|---|---|---|---|
| `super_admin` | 6 | **1023** | 6 |
| `admin` | 6 | **1023** | 6 |
| `chat_user` | 1023 | 1023 | 97 |
| `ssb` | 0 | 0 | 0 |
| `uploader`, `auditor` | 0 | 0 | 0 |

No `document_roles` row was added, changed or removed, and no Qdrant payload
was modified. The change is the scoped permission plus the application
honouring it in the SSB corpus, the SSB inventory and `ssb:` file endpoints.

## 4. Backup

| Item | Value |
|---|---|
| Backup folder | **`D:\backups\deploy-1.0.11-20261217-122902`** |
| Contents | `postgres.dump` (9.7 MB), Qdrant snapshot `chunks_bge-m3_v1-…-3.snapshot` (100 MB), `qdrant_backup.json`, `storage.tar` (305 MB), `env`, `tls/`, `role_grants_before.json` |
| Verification | `SHA256SUMS` lists every file (7 entries + the grant record) |
| Permission-state record | `data/deployments/1.0.11_predeploy/role_grants_before.json` and `role_grants_after.json` |

The 1.0.12 deployment reused this backup: it changed no database, storage or
Qdrant content (verified below), only the image and the seeded permission.

## 5. Database and Qdrant integrity after deployment

| Item | Value |
|---|---|
| DB revision | `5d2c9a7b41e0` (unchanged) |
| documents / versions / chunks / units / tables | 1037 / 1038 / 12081 / 1542 / 194 (unchanged) |
| SSB documents | 1023 (unchanged) |
| Qdrant collection `chunks_bge-m3_v1` (alias `chunks`) | 8913 points (unchanged) |
| Role document grants | unchanged (only a new role permission row) |

## 6. Rollback

Images `rag-backend:1.0.10` (`5056b62de469`) and `1.0.11` (`3f197b8bf968`) are
preserved. No data step is needed.

```powershell
cd D:\arabic-rag-system
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.10' | Set-Content .env -NoNewline
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```

Optional permission-state restore (not required: the 1.0.10 code ignores the
new permission, and the grants are additive):

```sql
DELETE FROM role_permissions WHERE permission_id = (SELECT id FROM permissions WHERE name='view_all_ssb_documents');
DELETE FROM permissions WHERE name='view_all_ssb_documents';
```

Full data restore, only after a data incident: `docs/SSB_PRODUCTION_ROLLBACK.md`
and `scripts/restore.sh D:\backups\deploy-1.0.11-20261217-122902`.

## 7. Verification after deployment

* `https://localhost/api/health` 200; api/worker on the validated image ID.
* ADMIN and SUPER_ADMIN reach 1023/1023 SSB documents and 7981 reachable
  points; EN and AR retrieval return hits; the SSB inventory equals
  `chat_user`'s.
* `ssb` and `auditor` reach 0 documents and 0 points.
* 25/25 public SSB questions and 79/100 production questions - identical to
  the 1.0.10 baseline. NSPO answer 62, page 100.
