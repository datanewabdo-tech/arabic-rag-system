# WS0 baseline audit - 2026-12-20

All values below were measured in this session; historical claims from earlier
reports are marked as such and were checked against the actual environment.

## Environment

| Item | Measured value |
|---|---|
| OS | Windows 11 (`Windows-11-10.0.26300-SP0`) |
| WSL | WSL2, default distribution Ubuntu |
| Python (host) | 3.12.3 (`C:\Users\PC\AppData\Local\Programs\Python\Python312`) |
| Python (backend image) | 3.12.15 (`rag-backend:1.0.23-candidate`) |
| Docker | 29.9.3, build 5457199 |
| GPU | NVIDIA GeForce RTX 4070 Ti, 12,282 MiB, driver 610.88 |
| GPU memory while the reference stack was loaded | 11,737 MiB used / 258 MiB free (vLLM + Ollama `llama-server` + desktop apps) |
| RAM | 62.66 GiB visible to Docker |

## Repository

| Item | Value |
|---|---|
| Path | `D:\arabic-rag-system` |
| Branch | `phase32-evidence-first-intelligence` |
| Commit at start | `cd37d33` |
| Working tree | modified: `eval/phase37/build_independent_sets.py`, `eval/phase37/results/corrective_eval.json`, `eval/phase37/results/verifier_eval.json`, `eval/phase37/run_sealed.py`, `tmp_set_image.py` (pre-existing user changes, preserved); many untracked `tmp_*`, eval and docs artifacts (preserved) |

## Containers and images (reference stack, not deployed to)

| Container | Image | Status |
|---|---|---|
| `rag-prod-api-1` | `rag-backend:1.0.19` (`sha256:4007a1d9e6bb...`) | Up, healthy |
| `rag-prod-worker-1` | `rag-backend:1.0.19` | Up |
| `rag-prod-postgres-1` | `postgres:16.16-bookworm` | Up, healthy |
| `rag-prod-qdrant-1` | `qdrant/qdrant:v1.20.2` | Up, healthy |
| `rag-prod-redis-1` | `valkey/valkey:9.2.1-trixie` | Up, healthy |
| `rag-prod-vllm-1` | `vllm/vllm-openai:v0.31.0` | Up, healthy |
| `rag-prod-frontend-1` | `rag-frontend:1.0.0` | Up, healthy |

Candidate images on disk: `rag-backend:1.0.23-candidate`
(`sha256:6e32aa8de662...`, built 2026-12-19 22:12), `1.0.22-candidate`, `1.0.21-candidate`,
`1.0.20-candidate`, `1.0.19`/`1.0.19-candidate` (`sha256:4007a1d9e6bb...`), and older tags.
The 1.0.23 candidate therefore exists and matches the historical digest prefix.
The running stack is 1.0.19; nothing was deployed or restarted in this pass.

## Inference server settings (from the vLLM container)

- `--max-model-len 8192`, `--gpu-memory-utilization 0.85`, `--max-num-seqs 32`,
  served model `qwen3-8b-awq`, weights `/models/llm/Qwen3-8B-AWQ` (AWQ int4).
- **KV cache: 3.08 GiB, 22,416 tokens**; maximum concurrency for 8,192-token
  requests: **2.74x** (not 32). `max_num_seqs=32` is a ceiling the KV cache cannot
  sustain at full context. This is the real capacity limit on this 12 GB GPU.
- Weights + non-torch memory 5.82 GiB, peak activation 1.3 GiB, CUDA graphs 0.05 GiB.
- Embedding and reranker run on CPU (`EMBEDDING_DEVICE=cpu`, `RERANKER_DEVICE=cpu`).

## Data inventory (reference stack)

- PostgreSQL `rag`: 4 users, 1,037 documents, 1,038 document versions,
  12,081 chunks, 594 messages, 40 conversations, 28 tables, 17 permissions,
  46 role-permission rows, 6 roles (`admin`, `auditor`, `chat_user`, `ssb`,
  `super_admin`, `uploader`). Alembic revision `5d2c9a7b41e0`.
- Qdrant collection `chunks_bge-m3_v1`: 8,913 points, dense 1024 cosine +
  sparse BM25, payload indexes for chunk/document/version/roles/latest.
- SSB structured data lives in per-document DuckDB files under
  `data/storage/derived/<version-id>/tables.duckdb` (32 files mounted in the api
  container); `DUCKDB_PATH=/data/tables.duckdb` is a registry path, not a single
  database file.

## Protected artifacts (untouched)

- `tmp_set_image.py` (modified before this pass; preserved).
- `D:\backups\*` - deployment backups, sealed datasets, `.env` backups,
  `sealed_phase37` and `sealed_phase37_final2` (the latter holds
  `sealed_expected.json`, sha256 `ba2747ed...`).
- `eval/corpus/*` (source documents and manifest/ground truth), `eval/ssb/*.jsonl`,
  `eval/phase37/*_final.jsonl` and `sealed_results_final.json`.
- All untracked `tmp_*` user files.

## Baseline tests (executed)

Environment: `.venv-test` (uv, Python 3.12, project deps), Postgres deliberately
unreachable (`POSTGRES_PORT=59999`) so DB-backed tests skip exactly as before.

| Command | Result |
|---|---|
| `uv run --frozen python -m pytest -q` (backend + eval tests) | **587 passed, 82 skipped, 0 failed** (36.66 s) |
| `uv run --frozen python -m pytest -q tests` (backend only) | **577 passed, 58 skipped, 0 failed** (29.16 s) |
| `eval/ssb/run_ssb_eval.py --dataset questions.jsonl` on `rag-backend:1.0.23-candidate` | **25/25** (p50 0.48 s, p95 9.57 s) |
| `eval/ssb/run_inventory_eval.py --dataset inventory_questions.jsonl` on `rag-backend:1.0.23-candidate` | **36/36** (p50 0.81 s, p95 1.41 s) |

The earlier candidate-image suite result (578 passed, 57 skipped before this
pass's changes) is consistent with the above.

## Discrepancies / notes

- Historical "running reference stack 1.0.19" is confirmed; historical
  "candidate 1.0.23" is confirmed on disk.
- The host GPU was already at 11.7 GB used by the loaded stack, so a true "idle"
  GPU reading is not available without stopping the reference stack (not
  authorized). Loaded and under-load readings are recorded in the performance report.
- LibreOffice is not installed on the host, so legacy-format tests skip; the
  backend image provides it for ingestion runs.
