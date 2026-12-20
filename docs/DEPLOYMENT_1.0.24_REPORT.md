# Deployment report - rag-backend 1.0.24-candidate on the development stack

Date: 2026-12-20. Environment: the `rag-prod-*` development stack (there is no
production environment). Deployment authorized for this task only.

## What changed

| Item | Before | After |
|---|---|---|
| `.env` `RAG_BACKEND_IMAGE` | `rag-backend:1.0.19` | `rag-backend:1.0.24-candidate` |
| `api` container image | `sha256:4007a1d9e6bb...` | `sha256:949d68350443...` |
| `worker` container image | `sha256:4007a1d9e6bb...` | `sha256:949d68350443...` |

Compose diff (one line in `.env`; `docker-compose.prod.yml` itself is unchanged):

```
-RAG_BACKEND_IMAGE=rag-backend:1.0.19
+RAG_BACKEND_IMAGE=rag-backend:1.0.24-candidate
```

Only `api` and `worker` were recreated (`docker compose -f docker-compose.prod.yml
up -d --no-deps api worker`). Postgres, Qdrant, Valkey, vLLM and the frontend kept
their containers and images (uptime 24 h at the time of the report; api/worker
were recreated). No LLM, embedding, reranker, threshold, RBAC or vLLM setting was
changed: the deployed settings are still `verifier_mode=observe`,
`corrective_retrieval_mode=shadow`, `qwen3-8b-awq`, `BAAI/bge-m3`,
`BAAI/bge-reranker-v2-m3`, `rerank_min_score=0.22`.

The live stack still uses `db=rag`, Qdrant alias `chunks` →
`chunks_bge-m3_v1`, storage `/data/storage`; the isolated `rag_doclane` database
and `doclane_chunks` collection were not mixed in.

## Candidate identity

- Image: `rag-backend:1.0.24-candidate`
- Digest/id: `sha256:949d68350443c6d3776b6149e1567012cc4b3a22b98b8aa1c28342e806f224d8` (confirmed before deploying)
- Source commit: `add7f96` (backend source identical at the later docs-only HEAD `06335a5`)
- Rollback image available locally: `rag-backend:1.0.19` (`sha256:4007a1d9e6bb...`), also tagged `1.0.19-candidate`.

## Migration / schema check (step 2)

**No DB migration, Qdrant change or DuckDB layout change is required.**
The database is already at the only migration head `5d2c9a7b41e0`, and
`backend/app/db`, `retrieval/index.py`, `ingestion/stages` and `tables` are
unchanged since the 1.0.19 deployment commit (`dc9e07f`). The `migrate` service
was therefore not run.

## Backups (verified)

Location: `D:\backups\deploy-1.0.24-20261220-152643` (outside the repository).

| Backup | Size | Verification |
|---|---|---|
| `rag.dump` (pg_dump custom format) | 9,776,494 bytes | `pg_restore -l` readable: 177 TOC entries, 188 lines |
| `qdrant_chunks_bge-m3_v1.snapshot` | 100,312,064 bytes | SHA-256 `ae4ec734...657ac4b` matches the checksum reported by Qdrant |
| `duckdb/<version-id>/tables.duckdb` (31 files) | 57.6 MB | each opened read-only: 31/31 readable, 194 tables total |
| `.env`, `docker-compose.prod.yml`, `docker-compose.yml` | 3,662 / 6,799 / 1,872 bytes | copied intact |
| `containers_before.json`, `compose_ps_before.txt` | - | saved container configuration and stack state |
| `verify_backup.py`, `manifest.json` | - | backup verification script and result |

The verification script reported `RESULT: OK`.

## Checks run after deployment

| Check | Result |
|---|---|
| `/api/health` | `{"status":"ok","database":"ok"}` |
| Unauthenticated `/api/chat`, `/api/chat/status`, `/api/documents`, `/api/users` | all `401 not_authenticated` |
| Login with a wrong password (`admin`) | `401 invalid_credentials` (no user enumeration or detail leak) |
| API/worker containers | both on `rag-backend:1.0.24-candidate`; api healthy |
| Worker | RQ 3.0.1 started, listening on `ingest`; queue length 0 |
| SSB-25 (`eval/ssb/questions.jsonl`) | **25/25** (p50 0.44 s, p95 9.97 s) - matches reported 25/25 |
| Inventory-36 (`eval/ssb/inventory_questions.jsonl`) | **36/36** (p50 0.84 s, p95 1.29 s) - matches reported 36/36 |
| English document question (UDHR) | answered, sources `udhr.pdf`/`UNH_AR_TXT.pdf`, no abstention |
| Arabic document question (UDHR) | answered in Arabic, sources `udhr.pdf`/`UNH_AR_TXT.pdf`, no abstention |
| English SSB question (vessel-events time range) | `vessel-events coverage (376 records)` with both timestamp ranges |
| Arabic SSB question (same) | correct content, but answer language detection = `en` (the body is mostly English field lines) - known language-match limitation |
| Restricted-document check as `chat_user` (salary question) | 0 hits; 0 unauthorized restricted hits; all returned hits role-allowed |
| Streaming payload shape (in-process `_sse`) | `event: answer` + `data:` line; no forbidden fields (`EvidenceLedger`, raw evidence, `allowed_role_ids`) |

Results artifacts: `tmp_deploy_ssb25.txt`, `tmp_deploy_inventory.txt`,
`tmp_deploy_smoke2.txt`, and
`eval/ssb/results/ssb_eval_deployed_1_0_24.json`,
`eval/ssb/results/inventory_eval_deployed_1_0_24.json`.

## Not verified

- **Successful login for each role.** No development passwords exist in the
  environment, and the existing users cover only `super_admin` (admin,
  admin1), `chat_user` (abdelrahman) and `ssb` (ssb); there are no uploader,
  auditor or admin users. No user was created and no token was minted to work
  around this.
- **Authenticated HTTP streaming** and **file upload with ingestion through
  the API**, for the same reason. The worker is healthy and the streaming
  payload was checked in-process; an upload would have required a logged-in
  session and would have written into the live corpus.
- The `ssb` role login/access and the full role matrix over HTTP.

## Rollback

No schema change occurred, so a rollback is image-only:

```powershell
cd D:\arabic-rag-system
# restore the one-line .env change (or edit it back)
(Get-Content .env) -replace '^RAG_BACKEND_IMAGE=.*','RAG_BACKEND_IMAGE=rag-backend:1.0.19' | Set-Content .env -Encoding utf8
docker compose -f docker-compose.prod.yml up -d --no-deps api worker
```

`rag-backend:1.0.19` (`sha256:4007a1d9e6bb...`) is still on disk. Database
restore is **not** needed for this deployment; if ever required, the verified
dump is `D:\backups\deploy-1.0.24-20261220-152643\rag.dump` and the Qdrant
snapshot is in the same folder (restore only into an isolated environment
first).

## Outcome

Deployment succeeded and the executed checks passed. The only unverified items
are authenticated end-to-end flows that require credentials the environment does
not provide; they are listed above rather than claimed.
