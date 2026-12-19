# RAG 1.0.17 controlled development deployment - plan

Status: **BLOCKED at pre-deployment gate 1** (known concurrency defect, see the
deployment report). Nothing was deployed.

## 1. Authorized baseline and target

| Item | Value |
|---|---|
| Current backend | `rag-backend:1.0.12` = `sha256:dcd7a733c9be0bae38351a1649074ee785370c79607f8e0c91eea88f1eaa6fa8` |
| Current DB revision | `5d2c9a7b41e0` |
| Candidate source | commit `7ed566b` (HEAD of the branch is `693c05a`, docs only) |
| Candidate image | `rag-backend:1.0.17-candidate` = `sha256:954e79bfb6f6f9a404bdb091ea85aec2b33ac4ec51ed4a64c3e34a48910dda96` |
| Clean rebuild | `rag-backend:1.0.17-verify` = `sha256:116e1e201925c539eb5d9fc8b9a07932dfcf99039433933736b2e9669bee46fe` |
| Normalized app hash | `26adae911a22dc113ef97c4209cc3921b2615aa693e637b420ecb884e443dd8b` (candidate = rebuild) |

## 2. Steps

### Gate 1 - pre-deployment checks (BLOCKED)

- [x] Source commit and candidate digest verified.
- [x] Candidate contains the reviewed source (normalized `/app/app` hash equal to the clean rebuild).
- [ ] **`llm_cache` duplicate-key race fixed and tested** - NOT fixed: `backend/app/ingestion/enrich.py:341` uses `session.merge(...)` with no `ON CONFLICT` handling; the two-user evaluation produced `IntegrityError: duplicate key value violates unique constraint "llm_cache_pkey"` for `p_narr_red_sea_en`. No concurrency test exists.
- [x] DB revision compatible: no migration file changed; head `5d2c9a7b41e0` = production.
- [x] No unintended migrations or schema changes.
- [x] Disk space (D: about 471 GB free) and all `rag-prod` services healthy.

Per the deployment instruction, a known concurrency defect must not be deployed.
Deployment stops here.

### Gate 2 - backup (planned, not executed)
PostgreSQL `pg_dump -Fc`, Qdrant snapshot, `storage.tar`, `.env`, TLS, `SHA256SUMS`;
restore-test the dump into a scratch database; preserve `rag-backend:1.0.12`.

### Gate 3 - controlled deployment (planned, not executed)
Set only `RAG_BACKEND_IMAGE=rag-backend:1.0.17-candidate` in `.env`,
`docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker`,
`restart frontend`. Never `down -v`; never delete or reset volumes; no ingestion.

### Gate 4 - post-deployment verification (planned, not executed)
Health/readiness, frontend connectivity, login and RBAC, Arabic and English
retrieval, SSB inventory and statistics, proximity known cases, identity
conflicts, citations/provenance, PostgreSQL and Qdrant counts against
1,037 / 12,081 / 194 / 8,913 and revision `5d2c9a7b41e0`, concurrent requests and
cache behaviour, logs.

### Gate 5 - rollback (planned, not needed)
Only if a critical check fails: set `RAG_BACKEND_IMAGE=rag-backend:1.0.12`,
`up -d api worker`, restart frontend, keep all data, document the failure.

## 3. Condition to unblock

A new candidate that includes the race fix (`INSERT ... ON CONFLICT DO NOTHING`
for the cache row, or a retry on unique violation) with a concurrency test, then
a fresh independent verification and a new deployment authorization.
