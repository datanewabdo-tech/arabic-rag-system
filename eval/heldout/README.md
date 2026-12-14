# Held-out evaluation set (sealed)

`dataset.jsonl` contains nine held-out questions supplied by the owner on
2026-12-14. **Do not run it, and do not use it to tune prompts, thresholds,
retrieval settings or code.** It is the independent check of the accuracy
hardening; it loses its value once it influences a change.

Schema per line: `id, question_en, question_ar, expected_answer, expected_values,
expected_page, forbidden_values, forbidden_claims`. `expected_page` is the
**printed** page number of the IMF report, exactly as supplied. Expected answers
were not modified.

## Independence from the original 22-item evaluation

Compared against every question in `eval/live/dataset.jsonl` (the 22 answer
items, not the 2 probes):

**Excluded: none.** No candidate is identical or substantially equivalent to an
existing question. The closest pairs and why they are still independent:

| Candidate | Closest original | Why not equivalent |
|---|---|---|
| H01 (social spending +0.5% of GDP) | `primary_balance_targets` (primary surplus 4%/5%) | different fiscal aggregate, different values, different page |
| H07 (FDI proceeds to debt reduction; EGP 88 bn shortfall) | `primary_balance_targets`, `eff_draw` | H07 asks a corrective action and a shortfall amount; neither original states them |
| H04 (8 of 17 structural benchmarks) | `performance_criteria_table` | structural benchmarks (SB) are not quantitative performance criteria (QPC) |
| H05 (30 vs 50 entities) | H04 | different benchmark and different numbers |
| H06 (Green Lane failure) | H04 | different benchmark and a qualitative failure reason |
| H08 (public investment 74%) | `military_sectors_*` | different topic; no original question asks about public investment share |
| H09 (3–5 year divestment) | `military_sectors_*` | different subject (SOP divestment period) |
| H02, H03 | — | no original question mentions Takaful/Karama or filing rates |

## Verification of every fact against the stored report

Checked read-only against `egyea.pdf`, version `cea849b0-629a-49d9-b19a-da76f490e8e7`
(100 units). The report's text layer drops some letters ("hou ehold"), quoted as stored.

| ID | Stored PDF page | Printed page (kept) | Verified statement |
|---|---|---|---|
| H01 | 33 | 26 | "increase social protection and development spending by 0.5 percent of GDP by FY2026/27 through enhancing targeted cash transfers and allocating more resources to health and education" |
| H02 | 33 | 26 | "5.2 million households or 21 million citizens"; "total spending will be increased to 0.4 percent of GDP in FY2025/26 (proposed new structural benchmark)" |
| H03 | 33 | 26 | "the total tax return filing rate for registered taxpayers, including legal entities, is low at 22 percent" |
| H04 | 29 | 22 | "The authorities met eight of the seventeen structural benchmarks (MEFP, Table 2)." |
| H05 | 30 | 23 | "the report only covered about 30 entities compared to the 50 entities required under the SB" |
| H06 | 30 | 23 | "did not meet the SB on the expansion of a customs 'Green Lane' because some of the cargo in the 'green lane' still requires a documentary check ... firm progress in automating risk-based selection of control channels and increased the number of whitelisted companies" |
| H07 | 28 | 22 | "apply 100 percent of the proceeds from anticipated FDI of US$3 billion ... toward debt reduction ... shortfall in the primary balance surplus of roughly EGP 88 billion (US$1.8 billion)" |
| H08 | 96 (also 25) | 89 | "In 2022/23, the share of public investment reached 74 percent of total investment." |
| H09 | 96 | 89 | "the government plans as part of the SOP to divest from state-owned assets in non-strategic sectors within 3–5 years" |

The printed-to-stored offset is 6–7 pages (front matter), **not constant**: map
each question through this table when running, never with a fixed offset.

## Arabic translations

All nine questions have an Arabic `question_ar` (the minimum was four). The
translations keep the numbers, programme names and source references unchanged;
`expected_answer` and `expected_page` remain as supplied, in English.

## Running it later

1. Map `expected_page` to the stored page above.
2. Run as a `chat_user` (role id 4) with thinking disabled on the unchanged
   Qwen3-8B-AWQ configuration.
3. Score: every `expected_values` present, no `forbidden_values` present, none of
   the `forbidden_claims` stated, and the citation points to the mapped page.
4. Report per-question pass/fail, citation correctness and wrong-number cases
   separately, from one saved results file.
