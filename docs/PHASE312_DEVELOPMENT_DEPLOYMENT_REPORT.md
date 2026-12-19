# RAG 1.0.17 controlled development deployment - report

## Result

**NOT DEPLOYED.** The pre-deployment gate failed on a known concurrency defect,
as the deployment instructions require. No image was changed, no service was
restarted, no migration ran, no data was touched.

## 1. Preflight evidence

| Check | Result |
|---|---|
| Git | branch `phase312-global-identity-safety`, HEAD `693c05a` (docs), code `7ed566b` |
| Candidate image | `rag-backend:1.0.17-candidate` = `sha256:954e79bfb6f6f9a404bdb091ea85aec2b33ac4ec51ed4a64c3e34a48910dda96` (intended image, matches the authorized digest) |
| Running backend | `rag-backend:1.0.12` = `sha256:dcd7a733c9be…` on api and worker |
| DB revision | `5d2c9a7b41e0` (candidate head identical; no migration changed) |
| Documents / chunks / tables | 1,037 / 12,081 / 194 |
| Qdrant | 8,913 points |
| Services | api, worker, frontend, vllm, qdrant, postgres, redis healthy; `/api/health` 200 |
| Disk | D: about 471 GB free |
| `llm_cache` race | **NOT FIXED** |

## 2. The blocking defect

`backend/app/ingestion/enrich.py:341` writes the cache row with
`session.merge(...)`. Under two concurrent requests the SELECT-then-INSERT
sequence races and the second INSERT violates `llm_cache_pkey`. It was observed in
the Phase 3.1.2 two-user evaluation:

```
p_narr_red_sea_en IntegrityError: duplicate key value violates unique constraint "llm_cache_pkey"
```

No `ON CONFLICT` handling or retry exists in the branch (`git grep "ON CONFLICT"
backend/app/ingestion/enrich.py` is empty), and no concurrency test covers it.
Per the deployment instruction ("If the race is not fixed, stop and report. Do
not deploy a known concurrency defect.") the deployment was stopped.

## 3. What is ready

Everything else passed: the candidate is the reviewed source (normalized app hash
`26adae911a22…` equals the clean rebuild), the database needs no migration, the
unit suite is 547 passed / 53 skipped, the 25-question set 25/25, the vessel
inventory 36/36, NSPO 62/page 100, and the 100-question set 100/100 automated
(frozen 79, re-review 90).

## 4. Production state (unchanged)

`rag-backend:1.0.12` (`dcd7a733c9be`) on api and worker; healthy; `/api/health`
200; revision `5d2c9a7b41e0`; 1,037 documents, 12,081 chunks, 194 tables,
8,913 Qdrant points.

## 5. To proceed

Authorize a race fix, rebuild and re-verify a new candidate (e.g.
`rag-backend:1.0.18-candidate`), then re-authorize deployment. The
`phased-final-readiness`/`phase312` branches remain intact; nothing was lost.
