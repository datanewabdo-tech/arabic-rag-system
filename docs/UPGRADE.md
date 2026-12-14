# Upgrade guide

Every upgrade follows the same pattern:
1. Back up.
2. Change one thing.
3. Run `make doctor`.
4. Re-run the evaluation set (**Admin → Evaluation**) and, for performance changes, the
   load test.
5. Keep the change only if the numbers hold.

`dc` means `docker compose -f docker-compose.prod.yml`.

## 1. New application version

```bash
make backup
```

**Air-gapped:** build a new bundle with the new version (INSTALL §2), copy it to the
server, then run from inside it:

```bash
scripts/install_offline.sh --target /opt/rag --profile 12gb
```

It keeps `.env`, `data/` and the TLS certificate, loads the new images and sets
`RAG_VERSION`.

**Online:**

```bash
git pull && make images
```

Then set `RAG_VERSION` in `.env` and restart:

```bash
dc up -d
```

The `migrate` service applies database migrations before the API starts. Then run
`make doctor`, re-run the evaluation set, and read the release notes in
`docs/DECISIONS.md`.

**Rollback:** set the previous `RAG_VERSION`, then:

```bash
scripts/restore.sh data/backups/<before-upgrade>
```

Restoring is required when the new version migrated the database.

## 2. Bigger GPU (e.g. 24 GB+)

1. Install the card and driver; `nvidia-smi` must show it.
2. Merge `configs/profile_24gb_plus.env` into `.env`: the vLLM memory share, longer
   context, more concurrent sequences, OCR and vision on the GPU.
3. Optionally switch to a larger model (§3). The decision guide in
   [GPU_REMEASURE.md #19](GPU_REMEASURE.md) says which one is worth it.
4. Restart and measure:

```bash
dc up -d
```

```bash
make doctor
```

```bash
make load-test
```

5. Record the new numbers in `GPU_REMEASURE.md`, and raise `CONCURRENCY_CHAT_MAX_INFLIGHT`
   up to vLLM's reported maximum concurrency.

No document needs re-processing for a GPU change.

## 3. Changing the LLM

1. Check the model's licence (record it in `docs/DECISIONS.md`).
2. Download it on a connected machine and copy it to the server:

```bash
backend/.venv/bin/python scripts/download_models.py --only none --llm <hf-repo>
```

   The model must land in `models/llm/<name>/`; refresh `MANIFEST.json` with
   `--manifest-only`.
3. In `.env`: set `LLM_DIR=<name>`, `LLM_MODEL` / `ENRICH_MODEL`,
   `LLM_QUANTIZATION_LABEL`, and the vLLM limits.
4. Restart the model and the services that call it:

```bash
dc up -d vllm api worker
```

5. Run `make doctor` (the `llm` check), re-run the evaluation set, and run the load test.

Answers already given are not changed. New documents get descriptions from the new model;
to regenerate descriptions for existing documents, re-process from the `enrich` stage
(this costs LLM time).

## 4. Changing the embedding model (`reembed_all`)

Search uses one vector collection behind the alias `chunks`. A new embedding model needs a
new collection.

1. Copy the new model to `models/embedding/<name>/` and set `EMBEDDING_MODEL` and
   `EMBEDDING_LOCAL_PATH` in `.env`.
2. Stop ingestion so no new document lands in the old collection:

```bash
dc stop worker
```

3. Build the new collection from the stored text, without re-parsing any file:

```bash
dc run --rm api python -m app.cli reembed-all chunks_<model>_v2
```

   This builds `chunks_<model>_v2` and then switches the alias in one atomic step. Use
   `--dry-run` to build it without switching.
4. Set `QDRANT_COLLECTION=chunks_<model>_v2` in `.env` and restart:

```bash
dc up -d
```

5. Run `make doctor` (the `qdrant` check confirms the alias and the setting agree), then
   the evaluation set.
6. Once the answers have been checked, delete the old collection (backup first).

## 5. Reranker, OCR backend, quality thresholds, chunking

- **Reranker** (model or device): change `RERANKER_*`, restart api. No re-processing is
  needed. Re-calibrate `RETRIEVAL_RERANK_MIN_SCORE` with the evaluation set
  (GPU_REMEASURE #16).
- **OCR backend / quality thresholds:** change `OCR_*` / `QUALITY_*`, then re-process the
  affected documents from the `quality` stage (document page → Re-process). Earlier stage
  outputs and cached OCR results are reused.
- **Chunk sizes:** change `CHUNK_*`, then re-process from `chunk`. Embeddings and
  descriptions for the new chunks are recomputed.

On the command line, `python -m app.cli reprocess --dry-run` shows which documents would
re-run which stage after a settings or code change; without `--dry-run` it runs them.

## 6. Office page images

Documents uploaded before the Office rendering stage existed can get their page images
and citation mapping without re-parsing:

```bash
dc run --rm api python -m app.cli render
```

## Accuracy hardening (2026-12-14)

This release changes the prompt budget, table selection, retrieval gating and
answer prompts. No data is lost and no document needs re-uploading.

1. **Back up first** (`make backup`): a PostgreSQL dump and a Qdrant snapshot.
2. **New migration** `5d2c9a7b41e0` adds two nullable columns to `tables`
   (`structure_score`, `structure_flags`). `dc up -d` runs it through the
   `migrate` service.
3. **New/updated settings** (defaults are already correct in `.env.example`):
   - `CONCURRENCY_CHAT_MAX_INFLIGHT=2`, `CONCURRENCY_CHAT_QUEUE_MAX=8`,
     `CONCURRENCY_INGEST_PAUSE_WHEN_CHAT_INFLIGHT_OVER=2` (one or two users);
   - `RETRIEVAL_CROSS_LINGUAL_MIN_SCORE=0.05`;
   - `RETRIEVAL_INCLUDE_NEEDS_REVIEW=false` (needs_review documents are no longer
     retrieved; set `true` to restore the old behaviour).
4. **One-off index backfill** (idempotent, safe to re-run):
   `docker exec -w /app rag-prod-api-1 python /path/to/scripts/backfill_accuracy_20261214.py --apply`
   It sets `review_ok` on every Qdrant point (and the payload index) and records
   table structure flags for existing tables. Without it, existing points are
   still retrievable (an absent field counts as allowed), but needs_review
   documents stay visible and old tables keep no structure score.
5. Re-run **Admin -> Evaluation** (or `eval/live_eval.py`) before and after the
   change; keep it only if answer correctness and citation accuracy do not drop.
