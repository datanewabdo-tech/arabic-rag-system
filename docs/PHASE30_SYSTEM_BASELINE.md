# Phase 3.0 - system baseline (verified)

Date: 2026-12-17. Everything below was read from the running system, its
database, its Qdrant collection and its source code. Read-only; no change was
made.

## 1. Verified deployment

| Item | Value |
|---|---|
| Backend image | `rag-backend:1.0.12`, `sha256:dcd7a733c9be0bae38351a1649074ee785370c79607f8e0c91eea88f1eaa6fa8` |
| Frontend | `rag-frontend:1.0.0` |
| Containers | api (healthy), worker, frontend, vllm, qdrant, postgres, redis - all running |
| Database revision | `5d2c9a7b41e0` |
| Git | branch `fix/phased-final-readiness`, `aa8bf7a` at audit time (uncommitted: pre-existing `tmp_set_image.py` and scratch files, preserved) |

## 2. Hardware actually available to Docker

| Resource | Value | Source |
|---|---|---|
| CPU | 32 | `docker info` (WSL2 VM) |
| RAM | 64 GiB | `docker info` - **not** the host's full memory |
| GPU | NVIDIA RTX 4070 Ti, 12,282 MiB | `nvidia-smi` |
| GPU in use | 11,713 MiB | vLLM (`gpu_memory_utilization=0.85`) |

No `.wslconfig` override exists; Docker Desktop's WSL2 defaults apply.

## 3. Models (actual, not assumed)

| Role | Model | Where | Device |
|---|---|---|---|
| Generation LLM | `qwen3-8b-awq` (Qwen3-8B-AWQ, AWQ-int4), max model len 8192, thinking disabled | `/models/llm/Qwen3-8B-AWQ`, served by vLLM v0.31.0 | GPU |
| Embedding | BAAI/bge-m3, 1024-d dense | `/models/embedding/bge-m3` | CPU (`EMBEDDING_DEVICE=cpu`) |
| Reranker | bge-reranker-v2-m3 | `/models/reranker/bge-reranker-v2-m3` | CPU (`RERANKER_DEVICE=cpu`, fp16) |
| OCR / VLM | Nuqta Arabic OCR / Qwen3-VL-4B | `/models/ocr`, `/models/vlm` | CPU (not used in this phase) |

`Qwen3-14B-AWQ` is present on disk but not served and not benchmarked.

## 4. Qdrant

| Item | Value |
|---|---|
| Collection | `chunks_bge-m3_v1` (alias `chunks`) |
| Dense vector | `dense`, 1024-d, **Cosine** |
| Sparse vector | `bm25` (Qdrant IDF modifier) |
| Points | **8,913** |
| Points by corpus payload | `ssb` 7,998; `main` 51; **no corpus field 864** |
| Points with `review_ok=false` | 134 |
| Points with `is_latest=false` | 0 |
| Payload indexes | allowed_role_ids, chunk_id, document_id, file_type, is_latest, language, page, review_ok, slide, version_id |

The 864 points without a corpus tag were indexed before the field existed and
are treated as `main` by the retrieval filter. Main-equivalent points are
therefore 915 (51 + 864).

## 5. Corpus statistics (verified)

| Item | Value |
|---|---|
| Documents / versions | 1,037 / 1,038 |
| SSB documents / versions | 1,023 / 1,023 |
| Chunks | **12,081** = 3,078 parent + 9,003 child |
| SSB chunks | 10,639 = 2,641 parent + **7,998 child** (the SSB Qdrant points) |
| Main-corpus chunks | 1,442 = 437 parent + 1,005 child |
| Qdrant points | 8,913 = 7,998 SSB + 915 main-equivalent |
| Child tokens | p50 337, p95 395 (target 400) |
| Parent tokens | p50 1,169, p95 1,470, max 1,500 |
| Parent/child integrity | 9,003 children, all with an existing parent in the same version; 0 orphans; 0 parents without children |
| Units / tables | 1,542 / 194 |

### Reconciling the contradictory historical figures

| Historical claim | Verified explanation |
|---|---|
| "44,083 chunks" | **Not reconcilable with the live system.** No collection, table or count has that size today; the production database has 12,081 chunks and 8,913 points. It likely belongs to an older or different environment. Treated as unsupported. |
| "864 Qdrant points and 954 child chunks" | The 2026-12-14 audit of the **main corpus before SSB ingestion**: 864 points, 954 child chunks, 420 parents. The 90-chunk gap was the superseded version of the Arabic arms-smuggling report (documented in `docs/AUDIT_2026-12-14.md`). Today main has 1,005 child chunks and 915 points (51 newly tagged + the same 864). |
| "915 main points and 7,998 SSB points" | Exactly current: 915 + 7,998 = 8,913. |

## 6. Retrieval architecture

1. Language detection in code (`app/core/language.py`).
2. Optional cross-lingual translation of the query (LLM, cached).
3. One Qdrant hybrid query: dense (bge-m3) + BM25 sparse prefetches for the query and its translation, fused by **Reciprocal Rank Fusion** (`rrf_k=60`).
4. Permission filter (`allowed_role_ids` intersects the user's roles, `is_latest=true`, `review_ok`) applied inside the Qdrant query; optional corpus routing (`main`/`ssb`).
5. Rerank the 20 RRF candidates with the cross-encoder; keep the top 6 (12 for list/table questions, 8/10 for other routes).
6. Threshold `0.22` for the best hit; once it passes, further hits are kept down to `0.01`. A cross-lingual floor of `0.05` applies only when the translated query ranks the same passage in its top 3 and the query language differs from the passage language.
7. Parent expansion by `parent_id`, de-duplicated in rank order.
8. Context budget measured with the real tokenizer: 8192 model context minus the output allowance, prompt overhead and a safety margin; sources are formatted into the budget and the least relevant are dropped on overflow (3 attempts).

### Configuration in force

| Setting | Value |
|---|---|
| `RETRIEVAL_CANDIDATES` | 20 |
| `rerank_top_k` / `list_question_top_k` | 6 / 12 |
| `rerank_min_score` / `rerank_keep_score` | 0.22 / 0.01 |
| `cross_lingual_min_score` / `cross_lingual_rescore` | 0.05 / 10 |
| `rrf_k` | 60 |
| `include_needs_review` / `verification_enabled` | false / false |
| Chunk target / overlap / parent | 400 tokens / 1 sentence / 1,500 tokens |
| LLM context / max sequences | 8,192 / 32 |
| Chat concurrency | 2 in flight, queue 8 |

## 7. Arabic normalization (verified)

`app/core/arabic.py` normalizes **only for sparse/keyword search** (display text
and LLM input keep the original): NFKC, alef variants أإآٱ -> ا, ى -> ي,
ة -> ه, tashkeel removed, tatweel removed, Arabic-Indic and Persian digits ->
Western, whitespace collapsed, lower-cased. Tokens are homogeneous runs of
digits, Latin or Arabic letters.

Probes: `أحمد` = `احمد` -> `احمد`; `إسماعيل` -> `اسماعيل`; `آمنة` -> `امنه`;
`مُحَمَّد` -> `محمد`; `مـحـمـد` -> `محمد`; `١٢٣٤` -> `1234`;
`IMO ٩١٦٢٦٤٣` -> tokens `imo`, `9162643`. Normalization already exists; no new
implementation is needed (only its coverage in the dense path, which does not
use it, can be discussed).

## 8. Routing and deterministic layers

* Router: LLM JSON classifier with regex hints (`_SSB_QUESTION`, `_DATASET_HINT`,
  `_METADATA`, `_DOC_QUESTION`, ...), then one of fact, summary, compare,
  table_calc or metadata; SSB structured answers are attempted first for SSB
  questions (`app/ssb/query.py::compute`).
* Structured SQL: `app/generation/table_sql.py` (`permitted_tables` by
  document roles, `run_sql` with a read-only validator) over per-version DuckDB
  files.
* SSB tools: `app/ssb/query.py` (dataset inventory, vessel/fix history, gaps,
  distance, speed, geo radius/box, proximity, event associations,
  aggregate stats) and `app/ssb/inventory.py` (Phase 2.8 vessel/identifier
  inventory, not deployed).
* Citations: `SourceRef` per section/SQL/document; `Answer.cited` and invalid
  citation counting.
* Numeric verification: `app/generation/safety.py` number checks and
  `app/evaluation/numbermatch.py` (evaluation only).

## 9. Existing evaluation assets

* `eval/ssb/questions.jsonl` (25 public SSB questions) + `run_ssb_eval.py`.
* `eval/ssb/production_100_questions.jsonl` (100) + `run_production_100.py` +
  `production_100_review.json` (human verdicts) - baseline **79/100**.
* `eval/phase30/run_baseline_diagnostic.py` (this phase) - full retrieval
  artefacts, reproduced **79/100**.
* `eval/datasets/synthetic_v1.jsonl`, `eval/run_eval.py`, Phase B readiness sets,
  the SSB inventory set (36) and the sealed set (not used here).
