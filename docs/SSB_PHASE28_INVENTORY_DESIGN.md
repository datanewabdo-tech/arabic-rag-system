# SSB Phase 2.8 - inventory design (proposed, not implemented)

Status: **investigation complete, no code written**. The implementation plan
below is the smallest change that satisfies the mission; it waits for approval.

## 1. Principle

The inventory is a deterministic projection of the SSB structured tables that
the caller may read. It never uses Qdrant, semantic similarity or the LLM for
counts. The LLM may only phrase the deterministic result. Names never establish
identity; only validated identifiers (or explicit source keys) do.

## 2. Data model (in-memory dataclasses, no new database table)

```
Identifier(kind, original, normalized, valid, reason)
VesselObservation(dataset, record_id, source_document_id, source_file,
                  name_original, name_normalized, mmsi: Identifier|None,
                  imo: Identifier|None, callsign, observed_at,
                  extraction_method, quality, classification, flags,
                  identity_id | None)
VesselIdentity(inventory_id, mmsi, imo, name, callsign, status,
               first_seen, last_seen, datasets, observation_ids)
IdentityConflict(kind, value, sides[identifier], observation_ids)
```

`inventory_id` is derived deterministically (`mmsi:<n>` / `imo:<n>` of the
component's smallest member), never random.

## 3. Normalization and validation

| Field | Rule |
|---|---|
| MMSI | keep the original text; normalized = digits only (strip spaces, dots, `MMSI:`); valid = exactly 9 digits; **never** convert to int (leading zeros); invalid values are kept as observations |
| IMO | keep the original; normalized = digits only; valid = 7 digits **and** check digit `d7 == sum(di*(7-i)) % 10`; missing and invalid are different states |
| Name | keep the exact original (Unicode NFKC only for the search copy); normalized = NFKC + casefold + whitespace collapse; Arabic and English supported; no word removal; no fuzzy merge |
| Callsign | keep the original; normalized = upper-case, whitespace removed; evidence only, never conclusive alone |

## 4. Identity rules

1. Nodes are `mmsi:<valid>` and `imo:<valid>`. A row that contains both joins
   them (union-find).
2. Invalid identifiers never create or join identities; they stay attached to
   their observation as `INVALID_IDENTIFIER`.
3. `vessel_key`/`key` (`mmsi:...`, `imo:...`) is an explicit source key and
   counts as identifier evidence.
4. A component is one candidate identity. More than one MMSI or one IMO in a
   component is an `IDENTITY_CONFLICT` (all sides kept with their sources).
5. Name-only rows are separate observations. An exact normalized name match to
   a confirmed identity is `POSSIBLE_MATCH` ("possible name match - NOT
   identity"); it never merges. Near-miss names are listed for review only.
6. Every observation carries dataset, record id, source document/version and
   table file - the provenance required for every result.

## 5. Classification (per observation, with secondary flags kept)

`IDENTITY_CONFLICT` > `INVALID_IDENTIFIER` (only if no valid identifier) >
`CONFIRMED_IDENTIFIER` > `POSSIBLE_MATCH` > `NAME_ONLY_MENTION` >
`UNRESOLVED`.

The reported counts stay separate - never one "vessel total":

* confirmed unique vessels (distinct components with >= 1 valid identifier),
* possible matches,
* name-only mentions,
* identity conflicts (components and observations),
* invalid identifier observations,
* unresolved observations.

## 6. Engine

New module `backend/app/ssb/inventory.py`:

```
load_records(session, roles, storage) -> iterator[SourceRow]
    # reuses load_ssb_tables (permission-aware) for the 8 table documents
extract(row) -> VesselObservation        # per dataset column map
build(observations) -> InventoryResult   # union-find, conflicts, name index
query(result, kind, value, page, limit) -> InventoryPage  # stable order, total
render(page, lang, scope) -> str          # Arabic/English, completeness line
```

* Dataset-to-column map (actual columns): fixes `vessel_key,mmsi,at`;
  tracked-vessels `key,name,mmsi,imo,callsign,position_at`;
  vessel-events `id,vessel_key,occurred_at,kind`; ship-sightings
  `id,ship,hull,posted_at`; ais-contacts/area-contacts
  `id,name,mmsi,imo,callsign,seen`; screening-state `id,mmsi,first_seen`.
* Duplicate handling: a row is one observation. The same vessel in several
  datasets is one identity with several observations. Derived catalogue exports
  (`locations_export`, `geojson_exports`) are **not** read (they duplicate
  documents). `is_total_row` rows are skipped (currently zero).
* Every answer starts with the scope line: results cover the SSB records
  ingested and accessible here, not the upstream archive, and lists the
  datasets not ingested when the question is about completeness.

## 7. Routing

Extend `compute()` in `app/ssb/query.py` with an inventory branch placed
before the vessel-history branch:

* English: `all/list/every/show ... vessel names|ships`, `mmsi`, `imo`,
  `unique vessels`, `confirmed identit`, `name only`, `conflict`, `datasets
  containing`, `source records for`, `how complete`, `inventory`.
* Arabic: `جميع أسماء السفن`, `كل السفن`, `أرقام MMSI`, `أرقام IMO`,
  `السفن الفريدة`, `تأكيد الهوية`, `بالاسم فقط`, `تعارض`, `مجموعات البيانات
  التي تحتوي`, `السجلات المصدرية`, `مدى اكتمال`.

The same handler serves both languages (language only selects the rendering).
It must not fire for movement, distance, gaps, radius or bbox questions.

## 8. Pagination and export

* Answers show a page with `showing X-Y of TOTAL`, page number and "how to see
  the rest" ("show page N" or "show all").
* `SSB_INVENTORY_PAGE_SIZE` (default 20) and `SSB_INVENTORY_MAX_ROWS` (default
  500) in settings; nothing hard-coded in business logic.
* Export: a CLI command `python -m app.cli ssb-inventory --kind mmsi|imo|names|
  identities|conflicts --format csv|json --out <file> [--roles ...]` following
  the existing `ask` command's role handling. No new HTTP endpoint (the API has
  no export convention today); an endpoint can be added later if the client
  wants it.

## 9. Permissions

The inventory reads tables through `load_ssb_tables(session, roles, storage)`,
so it inherits the existing document grants and the Phase 2.7 SSB administrative
permission. No grant changes, no Qdrant involvement, no bypass. Export uses the
same role resolution as `ask`.

## 10. Performance (measured)

The full read-only scan of the 8 tables (15640 rows), identifier validation and
union-find completed in **3.7 s wall** including container start-up; the data is
static between ingestions. No index, snapshot table or cache is justified now.
If the scan ever exceeds a few seconds inside the API, a per-process cache keyed
by a data fingerprint (table version ids + row counts) will be added - not
before.

## 11. Tests and evaluation

* Unit (`backend/tests/test_ssb_inventory.py`): MMSI/IMO/name normalization and
  validation, leading zeros, nulls, empty strings, Arabic/English/mixed names,
  invalid values retained, duplicate rows, conflicts, name-only vs possible
  match, pagination totals and stable order, permission-filtered loading.
* Integration (eval script against the live read-only tables): every one of the
  8 datasets discovered, provenance on every row, counts equal the independent
  audit (818 MMSI, 427 IMO, 814 components, 4 IMO conflicts, 463 name-only),
  export totals equal inventory totals, Arabic and English questions equivalent.
* New evaluation set (>= 30 questions: 5 names, 5 MMSI, 5 IMO, 5 unique counts,
  5 dataset association, 5 classification/conflict; Arabic+English where
  practical), expectations computed from the source data by the committed
  audit script - never invented.
* Regression: backend suite, 25 public SSB questions, 100-question set
  (baseline 79/100), NSPO (62, page 100), permission tests.

## 12. Implementation plan (files)

| File | Change |
|---|---|
| `backend/app/ssb/inventory.py` | new engine (models, extraction, aggregation, pagination, rendering) |
| `backend/app/ssb/query.py` | inventory routing + handlers, reuse `load_ssb_tables` |
| `backend/app/core/settings.py` | page size / max rows settings |
| `backend/app/cli.py` | `ssb-inventory` export command |
| `backend/tests/test_ssb_inventory.py` | new unit tests |
| `eval/ssb/inventory_questions.jsonl` + `run_inventory_eval.py` | 30+ question evaluation |
| `docs/SSB_PHASE28_*` | implementation, validation, rollback reports |

No migration, no new table, no Qdrant change, no permission change, no model
change.

## 13. Risks

| Risk | Mitigation |
|---|---|
| Routing steals movement/geo/stats questions | inventory regex requires inventory wording; run the 25/100 sets |
| Name-based false identity | names never merge identities; possible matches labelled |
| Invalid identifiers inflate counts | separate validation; invalid never joins |
| BIGINT storage already lost leading zeros | report as a source limitation (2 short MMSI); never fabricate |
| Long answers / truncation | pagination with totals; export for full data |
| Document mentions treated as identity | document text is not part of identity unless an explicit validated identifier is extracted with evidence |
| Permissions | same loader and role resolution; export tested per role |
| Performance | 3.7 s measured full scan; only inventory questions trigger it |

## 14. Approval gate

Per the execution instructions, this is the end of Phase A. No application
code, database record, Qdrant payload, permission or image has been changed.
Implementation starts only after approval.
