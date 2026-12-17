# Phase 3.0 - final diagnosis (executive summary)

Baseline: `rag-backend:1.0.12` (`dcd7a733c9be`), reproduced 100-question result
**79/100**, 25/25 public SSB questions. Production was not changed.

## What is working

* **Deterministic SSB and maritime layer** - MMSI/IMO/name resolution,
  movement history, distance, gaps, radius/box geography, event association,
  dataset discovery. The 25-question public set passes 25/25 and the 10 smoke
  questions 10/10; every deterministic number was independently recomputed.
* **Hybrid retrieval for same-language questions** - bge-m3 dense + BM25 with
  RRF and the cross-encoder; same-language relevant passages score 0.4-0.99 and
  the top evidence is usually retrieved (e.g. README 0.97, Arabic maritime
  reports 0.93-0.97).
* **Arabic normalization for sparse search** - alef variants, diacritics,
  tatweel, Arabic-Indic digits and NFKC already work; nothing needs rewriting.
* **Parent/child retrieval** - 9,003 children all correctly parented, parents
  capped at 1,500 tokens, measured context budgeting with 0 overflow retries.
* **Permissions** - the role filter is applied inside Qdrant; the 100-question
  run had no permission leak.
* **The main RAG corpus** - NSPO 62 companies, page 100.

## What is failing

* 21 of 100 answers were wrong or unsupported: **7 automated failures** and
  **18 manually judged incorrect** answers. The automated-only rate (93.5%)
  overstates accuracy because the hardest answers read as plausible.
* Worst categories: **cross-dataset 1/6**, **documentation 3/7**, statistical
  3/5, abstention 9/12, vessel movement 9/11.
* Recurring failure types:
  - a deterministic capability exists but the router does not use it
    (visits, events near a position, per-kind counts, categories, registry
    totals);
  - the model answers confidently without evidence (invented MMSI for an
    unnamed news item, "2 news records in the original system");
  - names are treated as identity (`p_cd_sightings_en`);
  - documentation evidence is not retrieved because the relevant documents are
    `needs_review` or rank below noisy tables;
  - cross-dataset questions have no implemented join.

## Why it is failing

The earliest failing point is almost never the LLM:

| Cause | Count of the 7 automated failures |
|---|---|
| Router / tool selection | 4 |
| Retrieval gap / wrong context | 1 |
| Identity without evidence (referent missing) | 1 |
| Answer shape / evaluation criterion | 1 |

Secondary causes: cross-lingual reranker scores are 5-10x lower than
same-language scores (only 2 gate acceptances in 21 rescues, 9 answerable
questions lost); SQL can be accepted from the wrong table; context truncation
is silent; identifiers are not validated in the deployed resolver.

## What should be improved first

1. Route the existing deterministic tools correctly (A1).
2. Referent/identity guard - never resolve a vessel from a name-only
   reference (A2).
3. Table-selection guard (A7).
4. Documentation inventory from the registry (A4).
5. Cross-lingual reranker calibration, after building a labelled bilingual set
   (A5).

## What should not be implemented

Graph RAG, Graphiti, multi-agent or autonomous frameworks, a second vector or
graph database, a new embedding model, multi-vector retrieval, PostGIS/AGE, HyDE
with many rewrites, or fine-tuned Self-RAG. None is supported by the measured
failures; the failures are routing, identity-evidence and calibration problems.

## What Phase 3.1 should accomplish

Repair routing to existing deterministic capabilities, add the identity/referent
guard and the table-selection guard, add the documentation inventory, and
measure every change per item on the frozen 100-question set, the 25-question set
and new targeted tests - keeping cross-lingual calibration as the first item
that needs a new labelled bilingual evaluation set.

## Honest limitations of this diagnosis

* The 100-question baseline runs as `chat_user`; `admin` and `super_admin` were
  not exercised through the full chat path (no admin-role account exists).
* 12 of 100 questions are Arabic; the bilingual conclusions are therefore
  directional and need the dedicated bilingual set.
* Token counts in the reproduced run are low because the clone kept the
  production LLM cache (151 cache hits, 8 real calls).
* The 18 manual verdicts are one reviewer's strict reading, recorded with
  reasons in `eval/ssb/production_100_review.json`.
