# Phase 3.0 - improvement roadmap

Ranked from the measured baseline (79/100; 7 automated failures, 18 manually
judged wrong answers; cross-dataset 1/6; documentation 3/7). Each item names
the demonstrated problem, not a technology.

Priority A = immediate candidates, B = architectural extensions, C = gated
experiments (only with a demonstrated need).

## A. Immediate candidates

| # | Improvement | Root cause addressed | Expected benefit | Complexity | Regression risk | Evaluation gate |
|---|---|---|---|---|---|---|
| A1 | **Route existing deterministic tools correctly** (visits, events near a position, per-kind event counts, observation categories, registry totals) before generic retrieval | Router/tool selection - 4 of the 7 automated failures and most manual ones | Fixes `p_mv_visits_en`, `p_geo_events_near_en`, `p_st_events_dec_en`, `p_st_categories_en`, `p_ds_total_records_en`; stops confident wrong answers | Low | Low-medium (routing regexes are sensitive) | 100-set per-item comparison (no hidden aggregate change) + 25-set + routing unit tests |
| A2 | **Referent and identity guard**: never resolve a vessel from "this news item/document/record" when no referent or identifier is given; name matches stay leads | Unsupported confident answer / identifier resolution without evidence (`p_ab_mmsi_from_news_en`) | Removes the most dangerous failure class | Medium | Medium (must not block legitimate follow-ups with history) | Identity-safety tests, sealed set, 100-set |
| A3 | **Exact identifier route with validation** (MMSI 9 digits, IMO check digit, Arabic-Indic digits) shared by the resolver and the inventory | Identifier handling is unvalidated in the deployed path | Prevents invalid identifiers from resolving; consistent MMSI/IMO answers | Low-medium | Low | Unit tests on normalization/validation + 25-set |
| A4 | **Documentation inventory from the registry** (the four `ssb:doc:*` documents) instead of one README section | Retrieval gap + wrong context selection (`p_doc_files_en`, `p_doc_theater_en`, `p_doc_limits_en`) | 3 questions, better documentation trust | Low | Low | 100-set + documentation unit tests |
| A5 | **Cross-lingual reranker calibration** (per-language-pair floor, or compare a multilingual reranker, or calibrate scores) | Cross-lingual scores 0.03-0.09 vs same-language 0.4-0.99; only 2 gate acceptances; 9 answerable questions lost | Improves AR->EN and EN->AR recall broadly | Medium | Medium (a lower gate admits noise) | A labelled bilingual set with retrieval precision/recall@k + MRR; 100-set; must not lower correct abstention |
| A6 | **Context selection and truncation transparency** (per-document cap is only in compare; summary keeps the first document; dropped sources are silent) | Wrong context selection, silent truncation | Avoids losing the second relevant document; honest answers | Low-medium | Low | 100-set + explicit truncation notes |
| A7 | **Table-selection guard**: reject an SQL answer whose table/columns do not contain the question's terms; fall back to text | Wrong table selection (`p_xl_redsea_ar`, `p_ab_news_original_en`, `p_ds_total_records_en`) | 3 questions, fewer confident wrong numbers | Medium | Medium (can turn some answers into "not found") | 100-set + table unit tests |
| A8 | **Number/date/unit verification against the deterministic source** (registry totals, computed aggregates) | Numeric attribution error (the number checker passed "2 news records") | Fewer wrong numbers | Medium | Medium | 100-set numeric subset + unit tests |
| A9 | **Evidence-aware abstention**: if the top evidence does not contain the asked entity/value, abstain instead of answering | Unsupported confident answer (news total, MMSI from news) | Fewer wrong answers, better correct-abstention rate | Medium | Medium (wrongful abstention) | 100-set: correct abstention up, wrong answers down, no answerable question lost |
| A10 | **Verified cross-dataset joins** (MMSI/IMO between events, fixes, sightings, reports) with explicit association labels | Cross-dataset 1/6 | 5 questions; a capability, not a threshold | High | Medium | New cross-dataset eval subset; must keep NOT-identity labels |

## B. Architectural extensions

| # | Extension | Root cause | Expected benefit | Complexity | Risk | Gate |
|---|---|---|---|---|---|---|
| B1 | Typed tool registry (fixed catalogue, schema-validated arguments) | Ad-hoc regex routing spreads across the code | Makes A1/A3/A10 composable; bounded planner becomes possible | Medium-high | Medium | Prototype on the same 100 set, max 6 tool calls, no score loss |
| B2 | Coverage statements + evidence ledger (per answer: datasets examined, sources, OBSERVED/CALCULATED/INFERRED labels) | Answers do not say what was examined; evidence classification is not represented | Trust, auditability, easier diagnosis | Medium | Low-medium | Additive; check the 100 answers keep passing |
| B3 | Claim verification (each factual sentence tied to a source) | Citation support failures | Fewer unsupported claims | High | Medium | Answer-correctness + citation-support metrics |
| B4 | Bounded query decomposition for multi-hop questions | Multi-hop failures (cross-dataset, compare) | Better multi-document answers | High | Medium | Multi-hop subset, max 6 tool calls |
| B5 | Relational evidence model / bi-temporal observations | Time and identity questions across datasets | Temporal reasoning, provenance | High | Medium | Only after A10 shows the need |

## C. Gated experiments (do not implement now)

| Experiment | Why gated |
|---|---|
| BGE-M3 multi-vector retrieval | Dense retrieval already retrieves the right evidence in most failures; the reranker/route is the bottleneck. Needs a measured recall gap first |
| Graph RAG / Graphiti temporal graph | Cross-dataset failure is a missing join, not a graph problem; no graph database should be added before A10 |
| Alternative embedding model | No recall evidence yet; the current model is cross-lingual and works |
| PostGIS | Only if geographic work grows beyond radius/bbox |
| Apache AGE | No measured graph need |

## Recommended order for Phase 3.1

1. **A1** routing repair (highest measured value, lowest cost).
2. **A2** identity/referent guard (highest safety value).
3. **A7** table-selection guard (stops confident wrong numbers).
4. **A4** documentation inventory.
5. **A5** cross-lingual calibration (needs the labelled bilingual set first).
6. **A6** context transparency.
7. **A8/A9** numeric and abstention hardening.
8. **A3** identifier validation.
9. **A10** cross-dataset joins (largest, after the small fixes are measured).

Every step is judged on the frozen 100-question per-item results, the 25-question
set and the new targeted tests - never on the aggregate alone.
