# SSB Phase 2.3 - deployment readiness

Final gate verification before the controlled deployment. Every item was
checked in the actual environment; nothing is taken from an earlier report.

Branch `fix/phased-final-readiness`, commit `95fc25e` (parent `cb1c6cf`).

## A. Source verification - PASS

| Check | Result |
|---|---|
| Branch | `fix/phased-final-readiness` |
| Commit `95fc25e` exists | yes (`git cat-file -t` = commit) |
| `backend/` working tree vs. commit | clean (0 changed files) - the build context is exactly the commit |
| SSB modules in the commit | `app/ssb/{__init__,sample,ingest,structured,query}.py` + `dataset_catalog.json`, `app/core/corpus.py` |
| Corpus filter in the commit | `permission_filter(..., corpus: str | None = None)` in `retrieval/search.py` |
| Routing in the commit | `_SSB_QUESTION`, `_SSB_INTENT`, `_DATASET_HINT`, `_premise_check` in `generation/pipeline.py` |
| Working tree | only the pre-existing `tmp_set_image.py` modification and untracked evaluation artefacts (preserved) |

## B. Candidate image verification - PASS (superseded by the final build)

`rag-backend:1.0.8-candidate` (`b7347172d121`) contained the SSB modules, the
corpus filter, the premise verifier, the catalogue and both CLI commands, but
it had been built from the working tree **before** the final formatting and
commit. Per the rule "if the candidate does not correspond exactly to the
approved final source, build a new production image", it was not deployed.

## C. Final build - PASS

| Item | Value |
|---|---|
| Tag | **`rag-backend:1.0.8`** |
| Image ID | **`sha256:d8f9a3a2affa136a2c433a58dd095dcd86136dda03c1f8ebbd2c09eaef261fb2`** |
| Source | commit `95fc25e` (clean `backend/` tree) |
| Build | `docker build --build-arg TORCH_FLAVOR=cu132 -t rag-backend:1.0.8 backend/` |
| Torch | 2.15.0+cu132 (CUDA 13.2) - same as 1.0.7 |
| Startup | `python -m app.cli api --host 0.0.0.0 --port 8000`, user `rag` |
| Verified inside | `app/ssb` (5 modules + catalogue), corpus filter, `premise.v1.yaml`, `ingest-ssb`, `repair-review-ok`, no sample data (`documents.jsonl` absent) |
| Previous release | `rag-backend:1.0.7` = `394d560cd810` - preserved, not overwritten |

## D. Database compatibility - PASS

* No migration file changed between the running image's source (`ce6317c`)
  and `95fc25e` (`git diff --stat` empty).
* Repository head = `5d2c9a7b41e0`; the database is at `5d2c9a7b41e0`.
* The new code only reads existing tables (no model/column change).
* The `migrate` service ran `db-upgrade` (no-op) + `seed-rbac` (idempotent)
  and exited 0 during deployment.

## E. Configuration and services - PASS

* Compose project `rag-prod`, file `docker-compose.prod.yml`.
* `RAG_BACKEND_IMAGE` changed from `rag-backend:1.0.7` to `rag-backend:1.0.8`
  (byte-verified as the only `.env` change; the previous file is in the backup).
* api, worker and migrate resolve to `rag-backend:1.0.8`; frontend stays
  `rag-frontend:1.0.0` (no frontend change), vLLM, Qdrant, Postgres and Redis
  images unchanged.
* Volumes, networks, health checks and restart policies unchanged.

## F. Permissions and security - PASS

Verified in Phases 2.1/2.2 and unchanged by the deployment: `chat_user` sees
SSB, no roles and unknown roles see no SSB table or point, `needs_review` is
excluded, corpus routing sits inside the same Qdrant filter, and citations
come only from permitted sources. Live probes are re-run in the smoke tests.
Authenticated concurrent HTTP isolation stays deferred (not a deployment
blocker).

## G. Backup and rollback - PASS

| Item | Value |
|---|---|
| Backup | **`D:\backups\deploy-1.0.8-20261216-212701`** (396 MB) |
| Contents | `postgres.dump` (9.5 MB), Qdrant snapshot (99 MB) + `qdrant_backup.json` (collection `chunks_bge-m3_v1`, alias `chunks`), `storage.tar` (305 MB), `env`, `tls/` |
| Verification | `SHA256SUMS`: **7/7 files OK** |
| Rollback | `docs/SSB_PRODUCTION_ROLLBACK.md` (restore `RAG_BACKEND_IMAGE=rag-backend:1.0.7`, `up -d api worker`, restart frontend; no data step) |
| Previous containers | api `79f7e5ae38be`, worker `bb051fb636a8` |

## Gate

All mandatory conditions verified -> deployment proceeded (Phase 2.4).
