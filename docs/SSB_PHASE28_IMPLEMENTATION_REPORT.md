# SSB Phase 2.8 - implementation report

Date: 2026-12-17. Baseline preserved: `rag-backend:1.0.12`
(`sha256:dcd7a733c9be…`, commit `caea4b5`). Nothing in production was changed.

## 1. What was implemented

A deterministic vessel and identifier inventory over the SSB structured tables
that the caller may read. No new database table, migration, index, Qdrant
change, model change or permission change.

| File | Change |
|---|---|
| `backend/app/ssb/inventory.py` | **new** engine: normalization/validation, record loading with provenance, identity components (union-find over valid identifiers only), classification, pagination, Arabic/English rendering, CSV/JSON export |
| `backend/app/ssb/query.py` | `compute()` routes recognised inventory questions to the engine before the dataset-inventory and vessel-history branches |
| `backend/app/core/settings.py` | `SSB_INVENTORY_PAGE_SIZE` (20) and `SSB_INVENTORY_MAX_ROWS` (200) |
| `backend/tests/test_ssb_inventory.py` | **new** 45 unit tests |
| `eval/ssb/inventory_questions.jsonl` | **new** 36-question evaluation set |
| `eval/ssb/run_inventory_eval.py` | **new** deterministic evaluation runner |

## 2. Datasets included and excluded

Included (all 8 SSB structured table documents, through the existing
document-role permissions):

| Dataset | Rows | Identity fields |
|---|---|---|
| fixes | 8250 | `vessel_key`, `mmsi` |
| tracked-vessels | 24 | `key`, `name`, `mmsi`, `imo`, `callsign` |
| vessel-events | 376 | `vessel_key` |
| ship-sightings | 462 | `ship` (name only) |
| ais-contacts | 38 | `mmsi`, `imo`, `name`, `callsign` |
| area-contacts | 758 | `mmsi`, `imo`, `name`, `callsign` |
| screening-state | 61 | `mmsi` |
| map-events | 5671 | none (no vessel columns) |

Excluded: every catalogue dataset that is not ingested (area sweeps, drone,
flight, GNSS cells/events, market, ship positions, thermal, place cache,
eez-enter events, downsampled tracks), the derived exports (they duplicate
`documents.jsonl`), and `is_total_row` rows (none present). Not ingested
entries are listed in every coverage answer.

## 3. Identity rules

* Nodes are **valid** MMSI and IMO values only. A row containing both joins them
  (union-find); `vessel_key`/`key` (`mmsi:…`, `imo:…`) is explicit source
  evidence. Invalid identifiers never join anything.
* One component = one candidate identity. More than one MMSI or IMO in a
  component = `IDENTITY_CONFLICT`, with all sides kept.
* A name never merges identities. An exact name shared with one confirmed
  identity is `POSSIBLE_MATCH` (labelled a lead, never identity); a name shared
  by several identities is a possible match flagged `ambiguous_name`.
* Name-only rows are `NAME_ONLY_MENTION`. Rows with no vessel field at all are
  not observations (counted separately).

## 4. Identifier validation

| Field | Rule |
|---|---|
| MMSI | original kept as text; valid = exactly 9 digits; never converted to int; 8-digit values stay visible as invalid, never zero-padded |
| IMO | original kept; valid = 7 digits **and** correct check digit; missing and invalid are different |
| Name | exact original kept; search form = NFKC + casefold + whitespace collapse; Arabic and English; no fuzzy merge |
| Callsign | uppercase, whitespace/dashes removed; supporting evidence only |

## 5. Duplicates and conflicts

* A row is one observation; the same vessel across datasets is one identity
  with several observations (e.g. MSC LEA II: 4869 fixes + 1 tracked-vessel +
  19 events = 4889 records).
* No parent/child record duplication is read: derived exports are excluded and
  the vessel-events/ship-sightings catalogue entries map to one physical table
  each, loaded once per document.
* Conflicts are reported, never resolved silently: 4 components with two MMSI
  for one IMO.

## 6. Completeness

Every answer states the scope (ingested and accessible records only, not the
upstream archive), and coverage answers list the datasets examined and the
not-ingested families. The declared completeness is "complete for the ingested,
accessible records", never "all vessels in SSB".

## 7. Permissions

The engine calls the existing `ssb_role_ids()` (Phase 2.7 permission) and then
filters by `document_roles` through a subquery. No grant was changed, no filter
bypassed. Verified: `chat_user`, `admin` and `super_admin` get byte-identical
answers; `ssb` and `auditor` get only "No SSB structured records are accessible
with this role."

## 8. Performance (measured on the production server)

| Operation | Time |
|---|---|
| Cold full scan (8 tables, 15,640 rows) + identity build | 0.54 s |
| Second build in the same process | 0.53 s |
| Full inventory answer (build + render) | 0.96-1.51 s |
| 36-question evaluation | p50 0.92 s, p95 1.42 s |

No cache, snapshot or new index is justified at this scale.

## 9. Numbers reconciled with Phase A

| Measure | Phase A | Final | Why |
|---|---|---|---|
| Identifier components | 814 | 812 | Phase A created nodes from invalid IMOs; identity now uses valid values only |
| Ambiguous names | 431 (naive) | 7 | 431 counted the normal MMSI+IMO pair of one vessel; 7 names map to several components |
| Distinct names | 1033 | 782 + 251 = 1033 | 782 attached to identities, 251 name-only |

## 10. Remaining limitations

* 49 SSB documents are `needs_review` with no searchable chunks.
* Document text mentions are not extracted into identity fields; a news mention
  stays name-only unless an explicit validated identifier is preserved.
* 2 MMSI values are 8-digit and 15 IMO values invalid in the source data; they
  are reported, not repaired.
* Source `name` columns contain noisy values (e.g. `@(@@@EDA;SKU&;*D2^0`); they
  are preserved and listed, not silently dropped.
* Structured-table grants differ per role (`chat_user` 97, `admin`/`super_admin`
  6, `ssb` 0) - unchanged; the inventory reads tables through document grants,
  so the counts are the same for the three authorised roles.
* The 36-question set exercises the deterministic layer directly, not the LLM
  phrasing (which cannot change the results by design).
* 18 E501 lint findings remain in the new file (long Arabic f-strings),
  consistent with the existing SSB modules.
