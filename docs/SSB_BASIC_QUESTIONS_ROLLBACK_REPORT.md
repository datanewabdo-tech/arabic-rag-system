# SSB basic-question fix - rollback report

## Result

**No rollback was executed.** All acceptance tests passed after the 1.0.19
deployment.

## 1. Current state

| Item | Value |
|---|---|
| Backend | `rag-backend:1.0.19` = `sha256:4007a1d9e6bb85ed78c1604505ffb0c6f931e2b8bac4987d24ec46a626959054` |
| Previous image | `rag-backend:1.0.18` = `sha256:3d30932c0811…` (preserved) |
| DB revision | `5d2c9a7b41e0` |
| Documents / chunks / tables | 1,037 / 12,081 / 194 |
| Qdrant | 8,913 points |

## 2. Rollback procedure (available, not needed)

```powershell
cd D:\arabic-rag-system
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.18' | Set-Content .env -NoNewline
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```

No data step: this deployment changed no database content and ran no migration.
Never delete or reset volumes. A data restore from
`D:\backups\deploy-1.0.19-20261219-170914` is only for a data incident.

## 3. Rollback triggers

Health failure, changed DB revision or counts, permission leak, a new wrong confident answer, or a regression in the 25-question set.

## 4. Readiness

The previous image is tagged locally, the `.env` change is one line, and a
verified backup exists.
