# SSB Phase 2.5 - deployment report (1.0.9, 1.0.10)

Scope: repair the production smoke failures found after the 1.0.8 deployment,
validate them against the SSB regression set, and deploy the validated image to
the production stack. No database, Qdrant, storage or model change was made.

## 1. Source changes

| Commit | Content |
|---|---|
| `dc5c5e4` | Routing pre-filter (`_SSB_QUESTION`, `_DATASET_HINT`), dataset-inventory disambiguation, AIS-fixes vs tracked-vessels stats, Arabic number/radius/range/bbox parsing, Arabic period labels, association branch cleanup |
| `9f00cb9` | The named-area geometry message is only given for spatial questions, not for "what does the Red Sea report say" |

Files: `backend/app/generation/pipeline.py`, `backend/app/ssb/query.py`,
`backend/tests/test_ssb_query.py`. New evaluation assets: `eval/ssb/smoke_questions.jsonl`,
`eval/ssb/check_production_integrity.py`, `eval/ssb/check_phase25_permissions.py`.

## 2. Validation before deployment

| Check | Result |
|---|---|
| `pytest tests/test_ssb_query.py` | 22 passed |
| `pytest tests` (backend) | 399 passed, 51 skipped (no Postgres/Qdrant in the test container), 0 failed |
| `eval/tests` | 2 failures only from the container lacking the `file` command; the known pre-existing `test_parse_corpus.py::test_every_text_fact_extracted` miss remains |
| Public SSB set (25 questions) | 25/25 |
| Reproduced smoke questions (10) | 10/10 |
| Ruff on touched files | No new findings vs `HEAD` (pre-existing E501/RUF/UP remain) |

## 3. Images

| Tag | Image ID | Source |
|---|---|---|
| `rag-backend:1.0.8` | `sha256:d8f9a3a2affa...` | `95fc25e` |
| `rag-backend:1.0.9` | `sha256:0e41aa085b6a...` | `dc5c5e4` |
| `rag-backend:1.0.10` | `sha256:5056b62de469...` | `9f00cb9` |

Built with `docker build --build-arg TORCH_FLAVOR=cu132 -t ... backend/`.
Verified inside each image: torch 2.15.0+cu132, the SSB modules, the routing fix,
and no SSB sample data. `1.0.7` and `1.0.8` are preserved.

## 4. Deployment

Only `RAG_BACKEND_IMAGE` in `.env` changed (1.0.8 -> 1.0.9 -> 1.0.10);
`docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker` then
`restart frontend` (nginx caches the upstream IP). The `migrate` service ran
`db-upgrade` (no-op, database at `5d2c9a7b41e0`) + `seed-rbac` and exited 0.

| Check | Result |
|---|---|
| api / worker image | `rag-backend:1.0.10` (`5056b62de469`), same ID in both |
| Health | `https://localhost/api/health` -> 200; api healthy |
| NSPO regression | 62 companies, cited to page 100 |
| SSB public set on the deployed image | 25/25 |

## 5. Data integrity around the deployment

`eval/ssb/check_production_integrity.py` (read-only) before 1.0.9 and after 1.0.10:
documents 1037, versions 1038, chunks 12081, units 1542, tables 194, users 4,
SSB documents 1023, Qdrant points 8913 (collection `chunks_bge-m3_v1`, alias
`chunks`), role grants identical. Conversations/messages changed only from
normal use and the two CLI regression probes (504 -> 506 messages).

## 6. Backups and rollback

| Deployment | Backup |
|---|---|
| 1.0.9 | `D:\backups\deploy-1.0.9-20261217-111148` (postgres dump, Qdrant snapshot, storage tar, env, tls, SHA256SUMS) |
| 1.0.10 | `D:\backups\deploy-1.0.10-20261217-114849` (same contents) |

Rollback (no data step, no migration): set `RAG_BACKEND_IMAGE` back to the
previous tag, `up -d api worker`, restart `frontend`. See
`docs/SSB_PRODUCTION_ROLLBACK.md`.

## 7. Access findings (not changed)

The SSB documents are granted to `chat_user` (1023 documents, 97 structured
tables), but `super_admin`/`admin` have 6 documents / 6 tables and `ssb` has none.
The evaluation therefore runs as `chat_user`, the authorized evaluation account.
Grant changes are a client policy decision and were not made.
