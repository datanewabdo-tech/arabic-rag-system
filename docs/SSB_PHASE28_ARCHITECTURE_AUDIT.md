# SSB Phase 2.8 - architecture audit

Read-only inspection of `rag-backend:1.0.12` (commit `ac93599`). File paths are
relative to `backend/`.

## 1. Complete path from question to answer

| Stage | Implementation |
|---|---|
| HTTP chat | `app/api/chat.py` -> `QueryPipeline.answer(question, cu.role_ids, history)` |
| Authentication | `app/api/deps.py::current_user` (JWT + session), permissions = union of the user's roles |
| Routing | `app/generation/pipeline.py`: `_route` (LLM router + regex hints), `_SSB_QUESTION`, `_SSB_INTENT`, `_DATASET_HINT`, `corpus_hint` |
| SSB structured layer | `app/generation/pipeline.py::_ssb_structured` -> `app/ssb/query.py::compute(question, lang, roles, session, storage)` |
| Retrieval | `app/retrieval/search.py::Retriever.search` with `permission_filter(role_ids, corpus=...)` inside the Qdrant query |
| Generation | prompt templates in `app/prompts/generation/*.yaml`; answers cite `SourceRef` |
| SSB tables | `app/ssb/query.py::load_ssb_tables` reads each version's DuckDB file from `data/storage/derived/<version>/tables.duckdb` |

## 2. The seventeen inspected areas

| # | Area | Where | Finding |
|---|---|---|---|
| 1 | Dataset catalogue | `app/ssb/dataset_catalog.json`, `eval/ssb/build_dataset_catalog.py` | Generated from the sample manifest + `documents.jsonl`; 55 entries with available/source totals, language, identifier fields, canonical/derived, `duplicate_of` |
| 2 | Registry and manifest | `app/ssb/sample.py`, `app/ssb/ingest.py`, catalogue `provenance` | Catalogue = manifest view; registry = live Postgres documents |
| 3 | Document registry | `documents` / `document_versions` (Postgres) | 1023 SSB documents, one latest version each |
| 4 | Structured storage | per-version DuckDB files + `tables` registry (`TableRecord`) | 97 table records across SSB documents (`duckdb_table`, `columns` JSON, `row_count`, `structure_score`) |
| 5 | Vessel tables | `ssb:table:tracked-vessels` (24 rows, 34 columns) | `key` (`mmsi:...`), `name`, `mmsi`, `imo`, `callsign` |
| 6 | AIS tables | `ssb:table:fixes` (8250), `ssb:table:ais-contacts` (38), `ssb:table:area-contacts` (758), `ssb:table:screening-state` (61) | `mmsi` is BIGINT; contacts also have `imo`, `name`, `callsign` |
| 7 | Ship-sighting tables | `ssb:table:ship-sightings` (462 rows) | `ship`, `hull`, `navy`; **no MMSI/IMO** |
| 8 | Vessel-event tables | `ssb:table:vessel-events` (376 rows) | `vessel_key` string, `kind`, `occurred_at`, `meta`, `dedupe_key` |
| 9 | Identifier extraction | implicit in `app/ssb/query.py::_vessels`, `_find_vessel`; no shared extractor | No normalization/validation module; `S.Vessel` holds raw strings |
| 10 | Entity resolution | `app/ssb/structured.py::resolve_vessel`, `app/ssb/query.py::_find_vessel`, `name_associations` | Exact/substring name or MMSI/IMO; no cross-dataset resolution, no MMSI<->IMO join, no conflict detection |
| 11 | Document mention extraction | ingestion/chunking only | Mentions stay as chunk text; 5937 SSB chunks contain a 9-digit number and 747 an "IMO ..." label, but none are extracted into identity fields |
| 12 | Inventory endpoints/tools | only `dataset_inventory()` and the chat answer; no API endpoint | No paginated inventory API, no export, no CLI inventory command |
| 13 | Question routing | `app/generation/pipeline.py` regexes + `app/ssb/query.py::_intent`/`_DATASET_QUESTION` | Inventory questions mostly have no route; 16/21 fall through to RAG+LLM |
| 14 | Structured query execution | `compute()` deterministic branches; `app/generation/table_sql.py::permitted_tables` + `run_sql` for text-to-SQL | SSB branches are regex-selected; no general inventory engine |
| 15 | Permission checks | `document_roles`, Qdrant `allowed_role_ids`, `can_see`, Phase 2.7 `view_all_ssb_documents` | Enforced inside the query; structured table grants are separate from document grants |
| 16 | Pagination and export | `app/api/documents.py` list has `limit`/`offset`; nothing else | No export endpoint (CSV/JSON/Excel) anywhere in the API; answers can be truncated without a total |
| 17 | Citation and provenance | `SsbResult.source_file/version/document/sheet`, `SourceRef`, `Answer.sources` | Per answer only; no per-vessel/identifier provenance |

## 3. How each question type is answered today

| Question | Method today |
|---|---|
| All vessel names / MMSI / IMO | semantic Qdrant retrieval + LLM (no deterministic handler) |
| Unique vessel count | deterministic, **fixes only** (`22 vessels, 22 MMSI, 23 IMO`) |
| Dataset discovery | deterministic dataset inventory |
| Which datasets contain a vessel | dataset inventory (not per vessel) |
| Vessel records in several datasets | dataset inventory (not per vessel) |
| Identifier conflicts / confirmed identifiers / name-only | semantic retrieval + LLM |
| Cross-dataset vessel associations | exact `vessel_key`/MMSI join in events + name substring leads (sightings) |
| Vessel movement / stats / geo | deterministic from `fixes.csv` (+ tracked-vessels)

## 4. Defects identified (evidence in `SSB_PHASE28_DATASET_COVERAGE.md`)

1. **No deterministic vessel/identifier inventory.** `compute()` has no branch
   for names, MMSI, IMO, identity evidence, conflicts or coverage.
2. **"Unique vessels" is not the corpus count.** It reads fixes only (22) and
   mixes in tracked-vessels IMO (23). Across the structured datasets there are
   818 distinct MMSI values (816 valid).
3. **No entity resolution.** A name is never linked to an identifier except by
   the vessel resolver inside one table. A naive count finds 431 names with
   several identifier values, but most of those are one vessel's normal
   MMSI+IMO pair; 7 names really are attached to several identity components
   (e.g. `aurora`, `libra`, `ramus`).
4. **No identifier validation in the answer path.** 2 MMSI values are shorter
   than 9 digits and 15 IMO values fail the check digit or the 7-digit shape
   (`108097800`, `1097681`, `1234570`, ...); they are used as ordinary values.
5. **Original identifier formatting is not preserved.** `mmsi`/`imo` are
   BIGINT in the DuckDB tables; a leading zero would already be lost (the two
   8-digit MMSI values may be exactly that).
6. **No per-vessel dataset map or provenance.** The only provenance is the
   table file of one answer.
7. **No conflict reporting.** Four IMOs are attached to two MMSIs each
   (e.g. `9247431` -> `613447808`, `631010161`).
8. **No completeness statement.** Answers never state which datasets were
   examined or that the corpus is a sample.
9. **No pagination or export for inventory results.**
10. **Map events cannot contribute to vessel identity** (5671 rows, no vessel
    identifier columns).
11. **49 SSB documents are `needs_review` with no chunks**, and the
    README/DATA_DICTIONARY points are excluded by `review_ok`: not everyone can
    search them.
12. **Catalogue counts are not upstream totals.** `source_total` is null for
    many entries (e.g. `vessels/`, `map_events/`, `ais_contacts/`).
13. **Catalogue entries share physical tables** (`ship_sightings/discovered`
    + `fleet` -> one 462-row table; `vessel_events/*` -> one 376-row table), so
    summing entries would double count.
14. **Structured table grants differ from document grants** (Phase 2.7 report):
    `chat_user` 97 tables, `admin`/`super_admin` 6, `ssb` 0 - unchanged here.

## 5. What already exists and should be reused

* `load_ssb_tables` (permission-aware DuckDB reader) and `_SSB_TABLE_KEYS`.
* `dataset_inventory` (catalogue + registry, Arabic/English rendering).
* `S.Vessel`, `S.parse_fixes`, `resolve_vessel`, `name_associations`.
* `SsbResult` provenance and the pipeline's deterministic answer path.
* The `chat_user`/`admin` document-visibility rule from Phase 2.7.
* The eval runner and review conventions of Phase 2.6.

No parallel storage, search engine or permission system is needed.
