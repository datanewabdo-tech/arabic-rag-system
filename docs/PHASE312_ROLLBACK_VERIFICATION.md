# RAG 1.0.18 deployment - rollback verification

## Result

**No rollback was executed.** All post-deployment verification checks passed
(see the deployment report). The rollback path was prepared and verified as
available.

## 1. Current state (verified after deployment)

| Item | Value |
|---|---|
| Backend | `rag-backend:1.0.18` = `sha256:3d30932c0811a1a336709c5cd08283ab2ece94ab4d4e05f7f634e71293ea9ba8` |
| Previous image | `rag-backend:1.0.12` = `sha256:dcd7a733c9be…` - preserved locally |
| DB revision | `5d2c9a7b41e0` (unchanged; no migration) |
| Documents / chunks / tables | 1,037 / 12,081 / 194 |
| Qdrant | 8,913 points |
| Health | `/api/health` 200; api healthy; frontend healthy |

## 2. Rollback procedure (available, not needed)

```powershell
cd D:\arabic-rag-system
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.12' | Set-Content .env -NoNewline
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```

No data step: the deployment applied no migration and changed no persistent
data. Do not delete or reset volumes. A data restore from
`D:\backups\deploy-1.0.18-20261219-155544` is only for a data incident and uses
`scripts/restore.sh`.

## 3. Rollback triggers

Health/readiness failure, changed DB revision or counts, permission leak, a new
wrong confident answer, or a regression in the 25-question set.

## 4. Verification of readiness

* The previous image exists and is tagged `rag-backend:1.0.12`.
* The `.env` change is one line and reversible.
* A full backup with verified checksums exists.
* The rollback commands are the ones already exercised in earlier phases.
