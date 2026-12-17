# SSB Phase 2.8 - dataset coverage

All values were read on 2026-12-17 from the live registry (`documents`,
`document_versions`, `tables`), the per-version DuckDB files and the generated
catalogue, as `chat_user` (full SSB document access; the Phase 2.7 rule gives
`admin`/`super_admin` the same documents). Nothing was written.

Terminology, strictly separated:

* **available** - records present in the locally ingested SSB sample file.
* **upstream** - the source system total (`source_total`); **unknown** when the
  catalogue has null, never estimated.
* **examined** - rows actually opened by this audit (all rows of the table).
* **ingested** - documents/records actually loaded into this system.

## 1. Structured SSB tables (the deterministic inventory's real sources)

15640 rows examined in total, across 8 table documents and 97 `TableRecord`
rows (the extra table records are report tables and documentation tables).

| Dataset (document key) | Storage | Status | Rows | Examined | Names | MMSI | IMO | Record identifier | Parent/child duplicates | Limitations |
|---|---|---|---|---|---|---|---|---|---|---|
| `fixes` (`ssb:table:fixes`) | DuckDB `abc7f456b14a_u1_t1` | ingested | 8250 | 8250 | 0 | 22 valid | 0 | `vessel_key`, `at` | same vessels as tracked-vessels (not duplicate records) | no name/IMO; capped sample |
| `tracked-vessels` (`ssb:table:tracked-vessels`) | DuckDB `6ca96211bc5d_u1_t1` | ingested | 24 | 24 | 24 | 23 valid | 23 valid | `id`, `key` | master identity table | 1 row without MMSI/IMO; structure score 0.7 |
| `vessel-events` (`ssb:table:vessel-events`) | DuckDB `7132e8e1d815_u1_t1` | ingested | 376 | 376 | 0 | 23 via `vessel_key` | 0 | `id`, `dedupe_key` | one table backs several catalogue kinds | event kind split in catalogue, not in table |
| `ship-sightings` (`ssb:table:ship-sightings`) | DuckDB `bef88265fe8a_u1_t1` | ingested | 462 | 462 | 250 | 0 | 0 | `id` | discovered/fleet share one table | name-only, no identifiers |
| `ais-contacts` (`ssb:table:ais-contacts`) | DuckDB `62269dcce4f1_u1_t1` | ingested | 38 | 38 | 36 | 38 valid | 8 (4 invalid) | `id` | - | 4 IMO fail check digit |
| `area-contacts` (`ssb:table:area-contacts`) | DuckDB `05c0798254b0_u1_t1` | ingested | 758 | 758 | 724 | 758 (2 invalid) | 397 (11 invalid) | `id` | - | 2 MMSI shorter than 9 digits; 11 invalid IMO |
| `screening-state` (`ssb:table:screening-state`) | DuckDB `2790238cfa98_u1_t1` | ingested | 61 | 61 | 0 | 61 valid | 0 | `id` | - | no name/IMO |
| `map-events` (`ssb:table:map-events`) | DuckDB `c05b6f11c9bf_u1_t1` | ingested | 5671 | 5671 | 0 | 0 | 0 | `id` | - | no vessel identifier columns at all |

Cross-table identifier facts:

* 818 distinct MMSI values overall: 816 valid 9-digit, 2 invalid (`42738630`,
  `62956631`, both in area-contacts).
* 427 distinct IMO values: 412 pass the check digit, 15 do not
  (`108097800`, `108971600`, `1097681`, `1122366`, `1234570`, `270000000`,
  `8277728`, `898934300`, `9256611`, `9288776`, `9325800`, `9335804`,
  `9342562`, `9643425`, `9876599`).
* 1033 distinct normalized vessel names; 463 name-only rows
  (462 ship sightings + 1 tracked vessel).
* 812 connected identifier components built only from valid identifiers
  (union of MMSI/IMO co-occurrence). The Phase A audit script reported 814 by
  also creating nodes from invalid IMO values; the inventory correctly keeps
  invalid identifiers out of identity.
* 4 IMOs are attached to two MMSIs each (`9046083`, `9175078`, `9247431`,
  `9318400`); no MMSI has two IMOs.
* A naive count finds 431 names with more than one identifier value, but that
  mostly counts the normal MMSI+IMO pair of a single vessel. The correct
  ambiguity measure - a name attached to several identifier components - is
  **7** (`aurora`, `libra`, `ramus`, `venus`, ...). Names are still never
  unique keys.
* MMSI spread across the structured datasets: 734 in one dataset, 62 in two,
  21 in three, 1 in four (`636026995`).

## 2. Catalogue entries (live inventory, 55 entries)

`available` is the local sample; `upstream` is the source total when the
catalogue states one, otherwise **unknown**. `ingested` is the number of
documents loaded into this system.

| Dataset | Status | Available | Upstream | Ingested |
|---|---|---|---|---|
| `ais_contacts/` | ingested | 38 | unknown | 1 |
| `area_contacts/` | ingested | 758 | unknown | 1 |
| `area_sweeps/` | not ingested | 75 | unknown | 0 |
| `map_events/` | ingested | 5671 | unknown | 154 |
| `observations/alert` | ingested | 15 | 15 | 1 |
| `observations/conflict` | ingested | 2000 | 13334 | 54 |
| `observations/drone` | not ingested | 2000 | 44163 | 0 |
| `observations/flight` | not ingested | 10000 | 123241 | 0 |
| `observations/gps` | not ingested | 10000 | 179330 | 0 |
| `observations/gps-event` | not ingested | 1000 | 2159 | 0 |
| `observations/maritime` | ingested | 237 | 237 | 6 |
| `observations/market` | not ingested | 2000 | 50130 | 0 |
| `observations/news` | ingested | 20000 | 226522 | 542 |
| `observations/ship` | not ingested | 1500 | 3756 | 0 |
| `observations/strike` | ingested | 2000 | 7037 | 54 |
| `observations/taranis` | ingested | 3000 | 19579 | 81 |
| `observations/telegram` | ingested | 3000 | 14975 | 81 |
| `observations/thermal` | not ingested | 2000 | 10290 | 0 |
| `place_cache/*` (15 entries) | not ingested | 43 | unknown | 0 |
| `screening_alert_state/` | ingested | 61 | unknown | 3 |
| `ship_sightings/discovered` | ingested | 426 | unknown | 12 |
| `ship_sightings/fleet` | ingested | 36 | unknown | 1 |
| `source_runs/` | operational | 17 | unknown | 0 |
| `vessel_events/ais_gap` | ingested | 197 | unknown | 5 |
| `vessel_events/dest_changed` | ingested | 37 | unknown | 1 |
| `vessel_events/dest_egypt` | ingested | 2 | unknown | 1 |
| `vessel_events/eez_enter` | **not ingested** | 1 | unknown | 0 |
| `vessel_events/eta_changed` | ingested | 40 | unknown | 1 |
| `vessel_events/position_jump` | ingested | 22 | unknown | 1 |
| `vessel_events/risk_alert` | ingested | 73 | unknown | 2 |
| `vessel_events/sanctions_hit` | ingested | 4 | unknown | 1 |
| `vessel_tracks/` | **not ingested** | 22 | unknown | 0 |
| `vessels/` | ingested | 24 | unknown | 2 |
| `ais_fixes` | ingested | 8250 | unknown | 1 |
| `locations_export` | derived | 33170 | unknown | 0 |
| `geojson_exports` | derived | 33192 | unknown | 0 |
| `reports` | ingested | 11 | unknown | 11 |
| `documentation` | ingested | 4 | unknown | 4 |
| `ship_sightings/` | ingested | unknown | unknown | 1 |
| `vessel_events/` | ingested | unknown | unknown | 1 |

The three previously reported gaps were rechecked and are unchanged:
`area_sweeps/` 0 of 75, `vessel_events/eez_enter` 0 of 1,
`vessel_tracks/` 0 of 22.

## 3. Document evidence (text corpus)

| Item | Value |
|---|---|
| SSB chunks | 10639 (2641 parent, 7998 child) |
| Chunks containing a 9-digit number | 5937 |
| Chunks containing an "IMO" label followed by 7 digits | 747 |
| Documents with no searchable chunk | 49 (`needs_review`, unreadable extraction) |
| Chunks excluded by the `review_ok` safeguard | 17 points of `README.md` and `DATA_DICTIONARY.md` |

A 9-digit number in a chunk is not proof of an MMSI (it may be a phone number,
a date fragment or an amount); nothing in the current pipeline extracts
identifier fields from document text. Document mentions therefore stay
`NAME_ONLY_MENTION`/contextual evidence unless an explicit, validated
identifier with surrounding text is extracted.

## 4. What is not covered, and why

* **Not ingested** (no local data): area sweeps, drone, flight, GNSS cells and
  events, market, ship positions, thermal, place cache, eez-enter events,
  downsampled tracks. Their vessel content cannot be inventoried.
* **Upstream totals unknown** for 20+ entries; no total is ever inferred.
* **Derived exports** (`locations_export`, `geojson_exports`) duplicate records
  already represented in `documents.jsonl`; they must not be counted as extra
  vessels.
* **Map events** have no vessel identifiers, so 5671 records are excluded from
  identity (they remain useful for place/time questions).
* **49 `needs_review` documents** cannot be searched by anyone.
* **Structured table grants** differ per role (chat_user 97, admin/super_admin
  6, ssb 0); this audit used `chat_user` for full coverage and records the
  others' limits.
