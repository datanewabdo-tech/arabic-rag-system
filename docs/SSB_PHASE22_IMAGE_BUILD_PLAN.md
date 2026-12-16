# SSB Phase 2.2 - production image build plan

Status: **Prepared**; a candidate image was built and verified locally
(**Tested**), but **nothing was deployed** and the running stack was not
restarted or changed.

## 1. Current state

| Item | Value |
|---|---|
| Source code | `fix/phased-final-readiness` (Phase 2.2 commit, see the final report) |
| Running backend image | `rag-backend:1.0.7` = `sha256:394d560cd810...`, built from `ce6317c` |
| Running image contains SSB code? | **No** (`/app/app/ssb` absent; `permission_filter` has no corpus argument) |
| Candidate image | `rag-backend:1.0.8-candidate` (local only) |
| Migrations required | **None** - no migration file changed; the database is at head `5d2c9a7b41e0` |

## 2. Build inputs

* `backend/Dockerfile`, base `python:3.12.15-slim-bookworm`, `TORCH_FLAVOR=cu132`
  (torch 2.15.0+cu132, same as 1.0.7).
* Build context `backend/` - `COPY app ./app` includes every module under
  `backend/app`, among them `app/ssb/` (with `dataset_catalog.json`) and
  `app/core/corpus.py`; prompts are under `app/prompts` and are included.
* The sample directory and evaluation data are **not** part of the context and
  are not in the image.
* No dependency was added in Phase 2.2: the SSB code uses the standard library
  plus the already pinned SQLAlchemy, Qdrant client and DuckDB.

## 3. Verification of the candidate image (to run before any deployment)

```bash
docker build --build-arg TORCH_FLAVOR=cu132 -t rag-backend:<next> backend/

# 1. SSB code and corpus filter present
docker run --rm --entrypoint sh rag-backend:<next> -c \
  "ls /app/app/ssb; grep -n 'corpus' /app/app/retrieval/search.py | head; \
   grep -c 'def _premise_check' /app/app/generation/pipeline.py; \
   ls /app/app/ssb/dataset_catalog.json /app/app/prompts/generation/premise.v1.yaml"

# 2. same torch flavor as the running image
docker run --rm --entrypoint python rag-backend:<next> -c \
  "import torch; print(torch.__version__, torch.version.cuda)"

# 3. commands exist
docker run --rm --entrypoint python rag-backend:<next> -m app.cli --help | grep -E 'ingest-ssb|repair-review-ok'

# 4. no sample/eval data inside
docker run --rm --entrypoint sh rag-backend:<next> -c "find / -name documents.jsonl 2>/dev/null | head"
```

Additionally run the backend test suite on the exact source commit (the code in
the image is that commit) before deploying.

## 4. Tagging and rollback

* Keep `rag-backend:1.0.7` (`394d560cd810`) untouched as the rollback image.
* Tag the new image with the next release number (`rag-backend:1.0.8` - or the
  operator's chosen tag); the `-candidate` tag is only for verification.
* Deployment is one line in `.env` (`RAG_BACKEND_IMAGE=...`) followed by
  `docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker` and a
  frontend restart (nginx caches the upstream IP). Rollback: set the line back
  to `rag-backend:1.0.7`, repeat, restart the frontend.
* No migration is involved, so rollback has no schema step.

## 5. Required before deployment

1. Explicit `DEPLOY` instruction.
2. The candidate image verified with the commands in §3.
3. The test suite green on the deployed commit (one known pre-existing parsing
   failure).
4. A fresh verified backup.

## 6. Candidate build result (verified)

| Item | Value |
|---|---|
| Tag | `rag-backend:1.0.8-candidate` |
| Image ID | `b7347172d121` |
| Size | 23.8 GB |
| Torch | 2.15.0+cu132 (CUDA 13.2), same as the running 1.0.7 |
| `app/ssb` | present (`__init__`, `sample`, `ingest`, `structured`, `query`, `dataset_catalog.json`) |
| Corpus filter | present (`permission_filter(..., corpus: str | None = None)`) |
| Premise verifier | present (`_premise_check`) |
| CLI | `ingest-ssb` and `repair-review-ok` present |
| Sample data inside the image | none (`documents.jsonl` not found) |
| Deployed? | **No** - the running api/worker still use `rag-backend:1.0.7` (`394d560cd810`) |

Caveat: the candidate was built from the working tree just before the final
formatting/commit; the committed source is semantically identical (formatting
only). A rebuild from the final commit is recommended immediately before a
future `DEPLOY`.
