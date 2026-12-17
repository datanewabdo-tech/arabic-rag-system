# Phase 3.0 - Arabic-English retrieval audit

Read-only audit of the deployed retrieval stack (`rag-backend:1.0.12`). Scores
come from the reproduced 100-question run (`eval/phase30/results/phase30_100.json`).

## 1. The four language paths (evidence from the run)

| Path | Example | Retrieval evidence | Outcome |
|---|---|---|---|
| AR question -> AR source | `p_xl_arms_ban_ar`: "ما القرار الذي فرض حظر السلاح على الحوثيين؟" | AR hit rerank **0.9872** (houthi OCR) | correct |
| AR question -> AR source | `p_narr_navy_ar` | AR hits 0.9736 / 0.9647 / 0.9294 (maritime reports) | correct |
| AR question -> AR source | `p_xl_redsea_ar` | AR hits **0.665 / 0.4827** (vessel-screening) | **incorrect** - refused; retrieval succeeded, the answer/route failed |
| AR question -> EN source | `p_xl_kanchana_ar` (English structured table) | deterministic SSB lane (no vector search) | correct (757 fixes) |
| EN question -> EN source | `p_narr_red_sea_en` | EN hits 0.4085 / 0.3852 / 0.3688 | correct |
| EN question -> EN source | `p_narr_houthi_en` | EN hit 0.7656 | correct |
| EN question -> AR source | `p_xl_resolutions_en` | AR hits **0.0916 / 0.0606**, accepted only by the cross-lingual gate | correct |
| EN question -> AR source | `p_narr_houthi_en` | AR hit 0.036 (below the 0.05 gate, unused) | answered from EN sources |

## 2. Dense retrieval

* `bge-m3` local, **CLS pooling + L2 normalization** (`app/retrieval/embeddings.py`),
  1024-d, Qdrant **Cosine**. Query and documents use the same encoder with no
  instruction prefix (as the model authors specify).
* Cross-lingual dense matching is the model's strength and it works: Arabic
  queries retrieve Arabic and English passages, and English queries retrieve
  Arabic OCR passages (examples above).
* Dense retrieval has no identifier awareness beyond the tokenizer: exact
  MMSI/IMO strings are just numbers in a vector. Exact identifiers should be
  served by the deterministic lane, not by similarity.

## 3. Sparse retrieval and Arabic normalization

* BM25 term-frequency document vectors, Qdrant applies IDF at query time
  (`Modifier.IDF`), query terms weight 1, `k1=1.2`, `b=0.75`
  (`app/retrieval/sparse.py`).
* Normalization **already exists** (`app/core/arabic.py`, verified live):
  NFKC; أ إ آ ٱ -> ا; ى -> ي; ة -> ه; tashkeel removed; tatweel removed;
  Arabic-Indic/Persian digits -> Western; whitespace collapsed; lower-cased.
  Tokens are homogeneous digit / Latin / Arabic runs, so `IMO ٩١٦٢٦٤٣`
  becomes `imo` + `9162643` and `MMSI:636018325` becomes `mmsi` + `636018325`.
* Verified probes: `أحمد` = `احمد` -> `احمد`; `إسماعيل` -> `اسماعيل`;
  `آمنة` -> `امنه`; `مُحَمَّد` -> `محمد`; `مـحـمـد` -> `محمد`; `١٢٣٤` -> `1234`.
* Consequence: no new Arabic normalization is needed for sparse retrieval.
  The only open point is dense retrieval, which by design does not use it.

## 4. Hybrid fusion

* Dense and BM25 prefetches (original query and its translation) are fused with
  **Reciprocal Rank Fusion** (`rrf_k=60`, 20 candidates), then reranked.
* RRF is scale-free, which suits two heterogeneous scorers; no score
  normalization is applied, so a candidate's fusion score is rank-based only.
* Corpus routing is a tag inside the same filter (`main`/`ssb`); the 864 points
  without a corpus field are treated as `main`.
* Duplicate removal: candidates are de-duplicated by chunk id when the two
  corpora are interleaved.
* Permission filter is applied inside the Qdrant query for every corpus.

## 5. Reranking

* `bge-reranker-v2-m3` on **CPU**, fp16 setting is inactive on CPU, max length
  **512**, truncation `only_second`, sigmoid scores in [0, 1].
* Passage = contextual header + child text. Max child chunk is 430 tokens and
  headers are 84 chars on average (605 max, ~150 tokens). A rough token
  estimate (chunk tokens + header chars/3) puts at most **1 of 9,003** passages
  near the 512 limit (max ~503), so truncation is not systematic but is
  possible for the longest chunk+header combinations and a long query.
* Gate: best hit must reach **0.22**, further hits are kept to 0.01; the
  **cross-lingual floor 0.05** applies only when the translated query ranks the
  same passage in its top 3.
* Measured score behaviour: same-language relevant hits score 0.4-0.99;
  cross-lingual relevant hits score 0.03-0.09. In the 100 set, 21 rerank
  rescues ran for 18 questions, only **2** were accepted by the cross-lingual
  gate, and **16 of those 18 questions ended `not_found`** - 9 of them were
  answerable (judged incorrect), 7 were correct abstentions.
* The gate therefore still rejects relevant cross-lingual evidence
  (e.g. `p_st_events_dec_en`, `p_cd_imf_en`, `p_geo_dense_en` where the best
  scores were below 0.22 and no passage was top-3 under both queries).

## 6. Parent/child retrieval and context

* Database integrity: 9,003 children, all with a parent in the same version;
  0 orphans; 3,078 parents, all with children. Child tokens p50 337 / p95 395;
  parent tokens p50 1,169 / p95 1,470 (cap 1,500).
* `_expand` fetches parents by id, de-duplicates in rank order, and falls back
  to the child when a parent is missing.
* Context budgeting uses the real tokenizer: 8,192 context minus output
  allowance, prompt overhead and safety margin; sources are formatted into the
  budget and the least relevant are dropped on overflow. Measured section text
  per retrieval call: p50 10,263 chars, p95 25,622, max 30,068; **0** overflow
  retries in the 100 run. Truncation is silent to the user (no note is added
  when sources are dropped), which is a transparency gap, not a crash.
* Summary route keeps the first document and up to 5 sections; compare keeps at
  most 2 sections per document and 5 documents.

## 7. Findings

| # | Finding | Evidence |
|---|---|---|
| B1 | Cross-lingual reranker calibration is the main bilingual weakness | cross-lingual 0.03-0.09 vs same-language 0.4-0.99; only 2 gate acceptances; 9 answerable questions lost |
| B2 | Arabic sparse normalization already works and needs no new implementation | probes above |
| B3 | Exact identifiers should not depend on semantic retrieval | MMSI/IMO questions answered by the deterministic SSB lane; dense hits are incidental |
| B4 | Arabic questions are only 12/100 of the evaluation | language mix of the set |
| B5 | Context truncation is silent | 0 overflow retries, max 30k chars, no user-visible note |
| B6 | Query translation quality varies (e.g. a Russian word inside an English->Arabic translation) | `p_cd_imf_en` retrieval record |
| B7 | Retrieval can succeed while the answer fails | `p_xl_redsea_ar`: AR hits at 0.665 but a refusal |

## 8. What this implies for Phase 3.1

Prioritise reranker calibration for cross-lingual pairs (per-pair threshold, a
multilingual reranker comparison, or score calibration) and a deterministic
exact-identifier route, before any change to embeddings or fusion. Do not
re-implement Arabic normalization.
