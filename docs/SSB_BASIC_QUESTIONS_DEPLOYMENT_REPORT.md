# SSB basic-question fix - deployment report

Status: **DEPLOYED AND VERIFIED** in the development environment.
Date: 2026-12-19.

## 1. Image and source

| Item | Value |
|---|---|
| Candidate | `rag-backend:1.0.19-candidate` = `sha256:4007a1d9e6bb85ed78c1604505ffb0c6f931e2b8bac4987d24ec46a626959054` |
| Deployed tag | `rag-backend:1.0.19` (same image id `4007a1d9e6bb`) |
| Source commit | `a10ed81` |
| Previous baseline | `rag-backend:1.0.18` = `sha256:3d30932c0811…` (preserved) |
| Runtime | Python 3.12.15, torch 2.15.0+cu132, cu132 flavour |

## 2. Preflight

* `abf38b0` (1.0.18 source) is an ancestor of `a10ed81`; only the three backend
  files above changed.
* `on_conflict_do_nothing` is present in the combined `enrich.py` - the
  `llm_cache` race fix is included.
* Unit suite in the candidate: **550 passed, 57 skipped**.
* DB revision `5d2c9a7b41e0`; no migration file changed.
* All `rag-prod` services healthy; 467 GB free.

## 3. Backup

`D:\backups\deploy-1.0.19-20261219-170914` - PostgreSQL dump, Qdrant snapshot and
alias map, `storage.tar`, `.env`, TLS, DB/image state records, `SHA256SUMS`
(**9 files verified, 0 bad**; `pg_restore --list` reads the dump). Volumes were
not touched.

## 4. Deployment

Only `RAG_BACKEND_IMAGE` changed (`1.0.18` -> `1.0.19`); api and worker were
recreated, `migrate` exited 0, frontend restarted. api healthy, `/api/health`
200. No ingestion, permission or model change.

## 5. State after deployment

| Item | Value |
|---|---|
| api / worker image | `rag-backend:1.0.19` (`4007a1d9e6bb`) |
| DB revision | `5d2c9a7b41e0` (unchanged) |
| Documents / versions / chunks / tables | 1037 / 1038 / 12081 / 194 (unchanged) |
| Qdrant | 8,913 points (unchanged) |

## 6. Known limitations (documented, not concealed)

* English-to-Arabic cross-lingual retrieval: the English deception question returns not found (8/9 in the Phase 3.1.3 basic set).
* 49 observation documents remain `needs_review`.
* The earlier LLM connection refusal was an operational outage.
* No unresolved `llm_cache` race: the fix is deployed and the two-user probe had 0 race errors.
