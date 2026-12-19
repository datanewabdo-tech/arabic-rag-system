# RAG 1.0.17 deployment - rollback verification

## Result

**No rollback was needed or executed**, because no deployment took place (the
pre-deployment gate failed on the unfixed `llm_cache` race). This document
verifies the rollback readiness of the current state.

## 1. Current state (verified, not changed)

| Item | Value |
|---|---|
| Backend | `rag-backend:1.0.12` = `sha256:dcd7a733c9be0bae38351a1649074ee785370c79607f8e0c91eea88f1eaa6fa8` |
| Containers | api (healthy), worker, frontend (healthy), vllm, qdrant, postgres, redis |
| `/api/health` | 200 |
| DB revision | `5d2c9a7b41e0` |
| Documents / chunks / tables | 1,037 / 12,081 / 194 |
| Qdrant | 8,913 points |

The previous image is preserved locally; there is nothing to roll back from.

## 2. Rollback procedure (available, not rehearsed)

If a future deployment of a later candidate fails a critical check:

```powershell
cd D:\arabic-rag-system
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.12' | Set-Content .env -NoNewline
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```

No database step: the candidate has no migration (`5d2c9a7b41e0`). All documents,
chunks, tables, permissions and Qdrant points are preserved. Restore from the
pre-deployment backup only after a data incident.

Verify after rollback: containers on `rag-backend:1.0.12`, `/api/health` 200,
counts and revision unchanged, NSPO 62/page 100.

## 3. Why no rehearsal

A rollback rehearsal would itself require deploying the candidate to production,
which is not authorized while the gate is blocked. The rollback path is
documented and the previous image is intact; it will be exercised only as part
of an authorized deployment.

## 4. Rollback triggers (for the future deployment)

Health/readiness failure, DB revision or counts changed, any permission leak,
any new wrong confident answer, or the sealed/25-question sets regressing.
