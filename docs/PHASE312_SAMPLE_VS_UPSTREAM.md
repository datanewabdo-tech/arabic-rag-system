# Phase 3.1.2D - sample versus upstream

## 1. Defect

`p_ab_news_original_en` ("How many news records are in the original SSB
system?") first answered "2 news records" from an unrelated documentation
table; after the Phase 3.1 SQL guard it answered an honest "not found". Neither
distinguished the local sample from the upstream source.

## 2. Implementation

`_UPSTREAM_Q` + `_upstream_answer` in `app/ssb/query.py`, answered from the
dataset catalogue and the live registry:

* dataset mapped from the question (`news`, `fixes`, `conflict`, `strike`,
  `taranis`, `telegram`, `maritime`, `drone`, `flight`, `gnss`, `thermal`);
* available in the local sample, upstream total in the catalogue (or
  "unknown (not stated)"), ingested documents;
* explicit statements: the upstream figure is catalogue metadata and was
  **not independently verified** against the upstream system; the local sample
  is not the upstream system and a sample count is never reported as the
  upstream total;
* answer state `not_ingested` (the upstream source records are not present
  locally).

If the dataset is not in the catalogue, the answer says the upstream total is
unknown and sets `no_match`. No count is ever taken from an unrelated table.

## 3. Verified answers

| Question | Answer |
|---|---|
| How many news records are in the original SSB system? (EN) | `observations/news`: 20,000 available in the sample; 226,522 upstream in the catalogue (unverified); 542 ingested documents |
| كم عدد سجلات الأخبار في النظام الأصلي؟ (AR) | same figures in Arabic |
| How many drone records are in the upstream source? | 2,000 available; 44,163 upstream; 0 ingested |

The values come from `dataset_catalog.json` (`available_count`,
`source_total`) merged with the registry (`ingested_count`), not from the LLM.

## 4. Evaluation

| Item | Before | After |
|---|---|---|
| p_ab_news_original_en | "2 news records" (wrong table) / later not found | accurate sample-vs-upstream answer; automated PASS; frozen verdict incorrect; Phase 3.1.2 re-review **correct** |
| ar_sample_vs_upstream (new Arabic suite) | - | PASS |

## 5. Limitations

The upstream total is catalogue metadata; it cannot be independently verified without access to the upstream SSB system. The answer says so instead of presenting it as measured.
