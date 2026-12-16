# Deployment report - RAG 1.0.7 (2026-12-16)

Deployment of the Phase D approved candidate
(`docs/PHASE_D_READINESS_2026-12-15.md`) on the production-like single-server
stack (`docker-compose.prod.yml`, project `rag-prod`).

**Readiness:** Phase D report and baseline were used as the approval basis
(abstention 12/12, completeness 11/13, regression 21/24, sealed 5/6, full suite
378 passed / 51 skipped / 1 known pre-existing parsing failure).

## 1. Deployed source

| Item | Value |
|---|---|
| Branch | `fix/phased-final-readiness` |
| **Deployed commit** | **`ce6317ce1b94f3b5abba81f21b7be141a450ce13`** |
| Phase C commit | `de0142f` |
| Previous candidate | `fd519ec72ad59b9e7e1f2aa12e05ae4aba6c2ab5` |
| Sealed dataset SHA-256 (verified unchanged) | `6575DA51AAEE9FAB4440B75DE88A07CA19EC1D68A59C50E57D59275B96C25CD7` |

The Phase D commit contains the R1/R2 warning boundary, the C05 column-name
guard and SQL status coverage, the S6 attribution retry, the A07 premise
verifier, the `review_ok` lifecycle correction and the repair CLI. The only
modified-but-uncommitted file in the tree is the pre-existing
`tmp_set_image.py` (repository root; not part of the backend build context and
not included in the image).

## 2. Images

| Image | ID | Size | Created |
|---|---|---|---|
| `rag-backend:1.0.7` (deployed) | `sha256:394d560cd8105c7b028c38fba001f4c5c9ec0cebb93aee14ccba8e008deb9224` | 23.8 GB | 2026-12-16 11:05 EET |
| `rag-backend:1.0.6` (previous, kept) | `sha256:ec29cf198518c19dad1b710c5ec515f658c346453d6dc0d7ab2c84295ff1c999` | 23.8 GB | 2026-12-14 14:22 EET |

Build: `docker build --build-arg TORCH_FLAVOR=cu132 -t rag-backend:1.0.7 backend/`
from commit `ce6317c`. Platform linux/amd64; torch `2.15.0+cu132` (CUDA 13.2),
the same flavor as 1.0.6; `/app/TORCH_FLAVOR` = `cu132`. Verified inside the
image: `_premise_check` present, `premise.v1.yaml` present, `repair-review-ok`
CLI present, `set_review_ok` present. The 1.0.6 image was not overwritten.

## 3. Pre-deployment state and backups

Recorded in `data/deployments/1.0.7_predeploy/`:

* `backend_1.0.6_image.txt`, `backend_1.0.7_image.txt`
* `containers_sanitized.json` (image, command, mount/network/restart policy and
  environment **variable names only** - no values, no secrets)
* `containers_before.txt` / `containers_after.txt`
* `volumes.txt` (`rag-prod_pgdata`, `rag-prod_qdrantdata`, `rag-prod_redisdata`)
* `compose_images_pre.txt`, `compose_services.txt`
* `data_counts_pre_pg.txt`, `data_counts_pre_qdrant.txt`
* `env.before` (previous `.env`; byte-identical to the new one except the image line)

Application backup (project procedure `scripts/backup.sh`):

| Item | Value |
|---|---|
| Backup folder | **`data/backups/20261216-105109`** (220 MB) |
| Contents | `postgres.dump`, Qdrant collection snapshot, `storage.tar`, `env`, `tls/`, `qdrant_backup.json` |
| Integrity | `SHA256SUMS`: **7/7 files OK** (`sha256sum -c`) |

No existing backup or volume was deleted.

## 4. Deployment

Configuration change: exactly one line of `.env` -
`RAG_BACKEND_IMAGE=rag-backend:1.0.6` -> `rag-backend:1.0.7` (verified
byte-identical otherwise). `RAG_VERSION` stayed `1.0.0` so the unchanged
frontend image (`rag-frontend:1.0.0`) is unaffected.

Command: `docker compose -f docker-compose.prod.yml up -d api worker`.

* Migrations: **none required**. No migration file changed between `fd519ec`
  and `ce6317c`; the database is at `5d2c9a7b41e0`, the head of the current
  migrations. The `migrate` service ran `db-upgrade` (no-op) + `seed-rbac`
  (idempotent) and **exited 0**.
* Recreated: `api` and `worker` on `rag-backend:1.0.7`.
* Restarted: `frontend` (nginx had cached the old api container IP and returned
  502 on `/api/health`; a restart re-resolved it - no configuration change).
* Untouched: `postgres`, `redis`, `qdrant`, `vllm`, volumes, models, TLS.

## 5. Post-deployment health

| Service | Image | Status |
|---|---|---|
| api | rag-backend:1.0.7 | healthy |
| worker | rag-backend:1.0.7 | up (RQ worker listening on `ingest`) |
| frontend | rag-frontend:1.0.0 | healthy; `https://localhost/` 200, `/api/health` 200 |
| postgres | postgres:16.16-bookworm | healthy |
| redis | valkey/valkey:9.2.1-trixie | healthy |
| qdrant | qdrant/qdrant:v1.20.2 | healthy |
| vllm | vllm/vllm-openai:v0.31.0 | healthy |

API logs show normal 200 responses; the worker logged a clean startup and is
listening.

## 6. GPU

* `nvidia-smi`: **NVIDIA GeForce RTX 4070 Ti**, 12,282 MiB total, **11,601 MiB
  in use** by the vLLM server, GPU active.
* The LLM (`qwen3-8b-awq`, Qwen3-8B-AWQ INT4) is served by vLLM on the GPU;
  vLLM image and configuration are unchanged.
* `EMBEDDING_DEVICE=cpu`, `RERANKER_DEVICE=cpu`, `OCR_DEVICE=cpu`,
  `VLM_DEVICE=cpu` are the pre-existing configured values (the documented
  CPU-default profile), not an unexpected fallback. No setting was changed.
* Every smoke question produced model output, so GPU inference is working.

## 7. RAG smoke tests (deployed 1.0.7, `chat_user` roles)

Run through `python -m app.cli ask` inside the api container
(`data/deployments/1.0.7_predeploy/smoke_out.txt`).

| # | Question | Result |
|---|---|---|
| 1 | NSPO companies (EN) | "approximately 62 companies [1]" - page 100 |
| 2 | NSPO companies (AR) | "حوالي 62 شركة [1]" - page 100 |
| 3 | Arms-embargo resolution (EN question, Arabic doc) | Resolution 2216, adopted 2015 [2] - page 6 |
| 4 | SDR purchase, March 15 2025 review | 922.87 million SDR, 45.3% [1] |
| 5 | Primary-balance surplus FY 2025/26 and 2026/27 | 4 percent then 5 percent of GDP [1] |
| 6 | Capital of Japan (unanswerable) | "not found" (`not_found=True`) |
| 7 | **S6: resolution listing the Houthis, year** | **Resolution 2624, adopted 2022 [2] - page 6** |
| 8 | **A07: UDHR and the death penalty** | **"not found" (`not_found=True`)** after the premise check |
| 9 | Hacker News LLM-compute story | "not found" - expected until the 51-point repair |
| 10 | Arms-embargo resolution (AR question) | القرار 2216 (2015) [1] - page 6 |

Citations and page references were present in every answered case; the not
found cases returned the fixed refusal. Per-question latency 8-21 s
(single user), under the 30 s target.

## 8. Data integrity (before -> after)

| Check | Before | After |
|---|---|---|
| Qdrant collection | `chunks_bge-m3_v1`, 915 points | identical |
| Qdrant alias | `chunks -> chunks_bge-m3_v1` | identical |
| PostgreSQL documents / versions | 14 / 15 | 14 / 15 |
| PostgreSQL chunks / units / tables | 1442 / 360 / 97 | identical |
| Users / conversations / messages | 3 / 32 / 419 | identical |
| Alembic revision | `5d2c9a7b41e0` | identical |
| Storage files | 241 | 241 |
| Volumes | pgdata, qdrantdata, redisdata | identical (same names) |

No document, chunk, embedding, table, upload or Qdrant point was changed. No
conversation or message was written by the smoke tests.

## 9. Known limitations / outstanding items

* **Hacker News visibility:** the code fix is deployed, but the 51 existing
  `news.txt.txt` points still carry `review_ok=false`. The repair tooling is
  prepared and tested (`python -m app.cli repair-review-ok`, manifest
  `docs/PHASE_D_REVIEW_OK_MANIFEST.json`) but **not executed** - it needs a
  separate authorisation. Until then, questions about that document return
  "not found" (as in smoke case 9).
* Sealed S2 keeps failing on a page expectation (page 7) while the correct
  value is cited to page 64 that contains it - dataset artefact, item unchanged.
* Pre-existing failures remain: UDHR Article 23 (C09), SOE counts (C13), and
  three Arabic live-set items; all also fail on 1.0.6.
* Operational note: after recreating the api container, the frontend nginx must
  be restarted (or reloaded) because it caches the upstream container IP.

## 10. Rollback

The previous release is intact and can be restored without touching data:

1. `rag-backend:1.0.6` still exists (`ec29cf198518`); the previous `.env` is at
   `data/deployments/1.0.7_predeploy/env.before`.
2. Set `RAG_BACKEND_IMAGE=rag-backend:1.0.6` in `.env`.
3. `docker compose -f docker-compose.prod.yml up -d api worker`
4. `docker compose -f docker-compose.prod.yml restart frontend` (upstream IP).
5. Verify `/api/health` and one smoke question.

No database migration was applied, so there is nothing to downgrade. Volumes
and backups are untouched.

## 11. Confirmation

Deployment succeeded with no rollback trigger: all services healthy, GPU
inference working, documents available, data counts unchanged, and the S6/A07
smoke behaviours correct.
