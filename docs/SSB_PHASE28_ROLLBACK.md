# SSB Phase 2.8 - rollback

The Phase 2.8 work adds application code only. It has **no migration, no new
table, no Qdrant payload change and no permission change**, so a rollback is an
image/code rollback with no data step.

## 1. Preserved baseline

| Item | Value |
|---|---|
| Production image | `rag-backend:1.0.12` (`sha256:dcd7a733c9be…`), never overwritten |
| Source commit | `caea4b5` (plus the Phase 2.8 commits on `fix/phased-final-readiness`) |
| DB revision | `5d2c9a7b41e0` |
| Latest full data backup | `D:\backups\deploy-1.0.11-20261217-122902` (PG dump, Qdrant snapshot, storage archive, env, TLS, SHA256SUMS) |

## 2. Rollback of a deployed candidate (only if it was deployed with approval)

```powershell
cd D:\arabic-rag-system
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.12' | Set-Content .env -NoNewline
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```

Verify: api/worker on `rag-backend:1.0.12`, healthy; `https://localhost/api/health` 200.

## 3. No restore needed

No database, Qdrant, storage or permission state was changed by this phase.
`SSB_INVENTORY_PAGE_SIZE` / `SSB_INVENTORY_MAX_ROWS` are optional settings that
1.0.12 simply ignores; they can stay in `.env` or be removed.

## 4. Rollback triggers

API or worker failing to start, existing RAG or SSB answers breaking, permission
behaviour changing, inventory counts inconsistent with the stored tables, or
any data-integrity change.
