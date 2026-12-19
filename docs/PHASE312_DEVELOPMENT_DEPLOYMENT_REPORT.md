# RAG 1.0.18 controlled development deployment - report

Status: **DEPLOYED AND VERIFIED** (development baseline; not a production
release). Date: 2026-12-19.

## 1. Authorized target and actual image

| Item | Value |
|---|---|
| Authorization | deploy `rag-backend:1.0.18-candidate` only after all gates |
| Candidate image | `rag-backend:1.0.18-candidate` = `sha256:3d30932c0811a1a336709c5cd08283ab2ece94ab4d4e05f7f634e71293ea9ba8` |
| Deployed tag | `rag-backend:1.0.18` (same image id `3d30932c0811`) |
| Source commit | `abf38b0` (`Phase 3.1.3: idempotent llm_cache writes ...`) |
| Previous baseline | `rag-backend:1.0.12` = `sha256:dcd7a733c9be…` (preserved) |
| 1.0.17 | **not deployed** (blocked, as authorized) |

## 2. Pre-deployment gates

| Gate | Result |
|---|---|
| `llm_cache` race fixed | yes: `cache_completion()` uses `INSERT ... ON CONFLICT (key) DO NOTHING` (`backend/app/ingestion/enrich.py`) |
| Concurrency test | 4 passed against PostgreSQL (2 threads, same key, one row, no exception), repeated |
| Backend unit suite | 547 passed, 57 skipped, 0 failed |
| SSB / Arabic-English / identity / proximity tests | included in the suite (phase31/31.1/31.2 tests all pass) |
| 25-question public SSB set on the candidate | 25/25 (p50 0.50 s, p95 9.58 s) |
| DB revision compatibility | `5d2c9a7b41e0`; no migration file changed |
| Candidate digest verified | yes, matches the authorization |
| Disk / services | D: about 471 GB free; all `rag-prod` services healthy |

## 3. Backup

`D:\backups\deploy-1.0.18-20261219-155544`

| File | Content |
|---|---|
| `postgres.dump` | `pg_dump -Fc` of the production database (9.7 MB) |
| `qdrant/chunks_bge-m3_v1/…snapshot` + `qdrant_backup.json` | Qdrant snapshot (100 MB) and alias map |
| `storage.tar` | originals, page images, derived tables (305 MB) |
| `env`, `tls/` | configuration and certificates |
| `db_state_before.txt`, `image_tags_before.txt` | revision, counts, image tags |
| `SHA256SUMS` | **9 files, all verified OK**; `pg_restore --list` reads the dump (188 entries) |

Volumes were never deleted or recreated; no `compose down -v` was run.

## 4. Deployment

Only `RAG_BACKEND_IMAGE` in `.env` changed (`rag-backend:1.0.12` ->
`rag-backend:1.0.18`); `docker compose -p rag-prod -f docker-compose.prod.yml
up -d api worker` recreated api/worker, the `migrate` service ran `db-upgrade`
(no-op) + `seed-rbac` and **exited 0**, and `frontend` was restarted for the
nginx upstream.

## 5. Post-deployment verification

| Check | Result |
|---|---|
| API health / readiness | `/api/health` **200**; api healthy |
| api/worker image | both `rag-backend:1.0.18` (`3d30932c0811`) |
| Frontend connectivity | frontend healthy; HTTPS 200 through nginx |
| Login / role filtering | no production password exists, so login was not exercised. Role filtering verified via the CLI as the real role rows: `chat_user` gets the SSB answer; `ssb` gets "not found" (no SSB grants, no leak) |
| English retrieval + SSB | "How many AIS fixes are recorded for MSC LEA II?" -> 4869, 1921.665 km, 5 gaps |
| Arabic retrieval + SSB | "كم عدد نقاط AIS المسجلة للسفينة MSC LEA II؟" -> Arabic answer with 4869, 5 gaps |
| Proximity | "Which vessels were observed near each other?" -> bounded search, `POSSIBLE ASSOCIATION - NOT CONFIRMED` |
| Identity conflict / referent | "Which MMSI belongs to the vessel named in this news item?" -> `INSUFFICIENT REFERENT`, no MMSI invented |
| AIS gap cause | "Cause: not recorded in the available AIS data." + 5 gaps + no-intent statement |
| Sample vs upstream | "How many news records are in the original SSB system?" -> catalogue/registry answer with the unverified-upstream caveat |
| Vessel inventory set (36) | **36/36** against production |
| PostgreSQL counts | documents 1,037, versions 1,038, chunks 12,081, tables 194 - **unchanged** |
| DB revision | `5d2c9a7b41e0` - unchanged |
| Qdrant | 8,913 points - unchanged |
| Role grants | unchanged (super_admin 12, admin 6, chat_user 1023, ssb 0) |
| Concurrent requests / cache | two identical questions in parallel: both answered, **0** `IntegrityError`/duplicate-key errors |
| Logs / worker | api startup clean, no errors; worker running, no tracebacks |
| Messages written by verification | 550 -> 554 (the verification questions only) |

## 6. Issues found

* **Two simultaneous users: about 36 s per answer**, above the 30 s target,
  matching the Phase 3.1.2 two-user p95 (30.98 s). CPU embedding/reranking and
  one GPU LLM are the limit; recorded, not changed in this deployment.
* Login was not exercised (no credentials were available and no password was
  reset).

## 7. Status

1.0.18 is the active development baseline. The sealed set, the 1.0.17 failure
findings and the Phase 3.1.3 remediation plan are unchanged and preserved.
