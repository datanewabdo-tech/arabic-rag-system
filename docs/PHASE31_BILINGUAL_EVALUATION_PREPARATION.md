# Phase 3.1 - bilingual evaluation preparation (no calibration change)

## 1. What was produced

`eval/phase31/bilingual_probe.py` and the labelled output
`eval/phase31/bilingual_labels.json` (34 passage rows from 8 queries: 14
relevant, 18 hard negatives, 2 queries without a target). The probe runs the
real dense, sparse, RRF and reranker stack with **no translator** (no LLM call)
and records for every row: query, question language, passage source language,
relevance label, dense rank/score, sparse rank/score, fusion rank/score,
reranker score, whether the question-level gate accepts, and whether the
passage reached the final hits.

Targets are located deterministically: child chunks of the expected document
family whose text contains a required fact string. Nothing is written to the
database or Qdrant.

## 2. Recorded ranks (best target per query)

| Query | Q lang | Target source langs | Dense best | Sparse best | Fusion best | Rerank best | In final hits | Best negative rerank |
|---|---|---|---|---|---|---|---|---|
| What is the MMSI of MSC LEA II? | en | en | 2 | 9 | 8 | 0.9989 | yes | 0.9989 |
| ما هو MMSI الخاص بالسفينة MSC LEA II؟ | ar | en | 2 | 9 | 6 | 0.9977 | yes | 0.9987 |
| What does the screening guide say about a sanctions match? | en | ar, en | 20 | 4 | 14 | 0.0462 | no | 0.3276 |
| ماذا يقول دليل الفحص عن تطابق العقوبات؟ | ar | ar, en | 4 | 63 | 16 | 0.0237 | yes (cross gate) | 0.2356 |
| Which vessel has MMSI 311000246? | en | - | - | - | - | 0 | no | 0.9396 |
| أي سفينة تحمل MMSI 311000246؟ | ar | - | - | - | - | 0 | no | 0.7749 |
| Which resolution imposed an arms embargo on the Houthis? | en | - | - | - | - | - | - | - |
| أي قرار فرض حظر السلاح على الحوثيين؟ | ar | - | - | - | - | - | - | - |

## 3. Findings

* **Dense retrieval is genuinely cross-lingual**: the Arabic MMSI query ranks the English tracked-vessels target 2nd, the same as the English query.
* **The reranker is excellent for identifier-heavy passages** (0.99 both languages) but gives the mixed-language screening-guide evidence 0.02-0.05: below the 0.22 gate. Only the 0.05 cross-lingual floor lets one in.
* **Target recall is the real bottleneck**: in the sanctions queries only 1 of 5 marked targets became a reranked candidate; the rest were not in the top-20 RRF list.
* Two queries have no deterministically locatable target (the "2216" fact is not in an indexed child chunk) and two (creole) have targets outside the dense/sparse top-100. These need human target selection before any conclusion.

## 4. Preliminary offline rule comparison (caveated)

On the 14 relevant / 18 negative rows:

| Rule | Recall | False accepts | Precision |
|---|---|---|---|
| Current (0.22) | 0.143 | 17 | 0.105 |
| Cross floor 0.05 for cross-language pairs | 0.143 | 17 | 0.105 |
| Rank-limited (fusion <= 6 and score >= 0.02) | 0.071 | 5 | 0.167 |

The two threshold rules are identical on this set (no relevant target scores between 0.05 and 0.22), and the rank-limited rule trades recall for precision. The set is too small and auto-labelled to decide anything - reported, not acted on.

## 5. Experiment design for separate approval

1. **Labelled set**: >= 100 relevant pairs, balanced over AR->AR, AR->EN, EN->EN, EN->AR, plus >= 100 hard negatives (adjacent table rows, same name different MMSI, the same passage under the translated query). Human relevance labels, sealed 30 %.
2. **Metrics**: precision@k and recall@k (k = 1, 5, 10), MRR, nDCG@10, correct abstention (no relevant passage -> no hit), wrongful abstention (relevant -> no hit), and reranker pairwise accuracy (relevant vs hard negative).
3. **Offline sweep**: same-language threshold 0.10-0.30, cross-language floor 0.02-0.15 with and without the "translated query top-3" condition; report the Pareto curve. No change to embeddings, models or multi-vector retrieval.
4. **Acceptance**: a rule replaces the current gate only if it raises recall without lowering precision on the sealed split, and the 25/100 sets keep their per-item results.

## 6. Limitations

* Auto-labelled targets, 8 queries, one reviewer absent: not a calibration set yet.
* Hard negatives are the top reranked non-targets, which can be near-duplicates of the target.
* Dense/sparse scores are recorded only for the top-100 of each retriever.
