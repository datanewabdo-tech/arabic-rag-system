# Phase 3.1.2 - production isolation evidence

## 1. Preflight (recorded before any change)

| Item | Value |
|---|---|
| Repository / branch | `D:\arabic-rag-system`, base `phase311-identity-abstention` at `18d4315` |
| New branch | `phase312-global-identity-safety` |
| Production backend | `rag-backend:1.0.12` (`sha256:dcd7a733c9be0bae38351a1649074ee785370c79607f8e0c91eea88f1eaa6fa8`) on api and worker |
| Frontend | `rag-frontend:1.0.0` |
| Health | `https://localhost/api/health` 200; all `rag-prod` services healthy |
| DB revision | `5d2c9a7b41e0` |
| Documents / chunks / tables | 1,037 / 12,081 / 194 |
| Qdrant | 8,913 points |
| Candidate available | `rag-backend:1.0.15-candidate` (`sha256:8ae8d32d855b…`) |

## 2. Isolation used

* Every write-capable test ran against a disposable PostgreSQL container
  (`rag-verify-pg`) restored from `D:\backups\phase30-baseline-20261217-163322\postgres.dump`.
  The LLM cache was emptied in the clone for Run B; the production cache was
  never touched.
* Qdrant, the LLM, embeddings/reranker and storage were read-only from
  production.
* Frozen evaluation assets were read only.

## 3. Post-run verification

| Item | Value |
|---|---|
| Production containers | api/worker still `rag-backend:1.0.12`, api healthy, frontend healthy |
| `/api/health` | 200 |
| DB revision | `5d2c9a7b41e0` |
| Documents / chunks / tables | 1,037 / 12,081 / 194 (unchanged) |
| Qdrant | 8,913 points (unchanged) |
| Deployments / restarts / migrations / ingestion | none |
| Clone | removed at the end of the run |

No production database, Qdrant collection, permission, role, environment
variable or image was modified. The new candidate `rag-backend:1.0.16-candidate`
is a separate tag and was not deployed or promoted.
