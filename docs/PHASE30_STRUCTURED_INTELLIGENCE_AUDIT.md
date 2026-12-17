# Phase 3.0 - structured and maritime intelligence audit

Read-only audit of the deployed deterministic layers (`rag-backend:1.0.12`):
`app/ssb/query.py`, `app/ssb/structured.py`, `app/generation/table_sql.py`,
`app/tables/*`. Evidence comes from the 100-question run, the Phase 2.8
verification, and direct probes against the production tables.

## 1. Capability matrix

| Capability | Status | Evidence / limitation |
|---|---|---|
| Exact MMSI lookup | **works** | `MMSI 636018325` -> MSC LEA II (mmsi, imo 9162643), deterministic regex + `resolve_vessel` |
| Exact IMO lookup | **works, unvalidated** | `IMO 9162643` -> the same vessel; `IMO 1234570` -> nothing. No IMO check-digit validation in this path (only the undeployed 2.8 inventory validates it) |
| Vessel name lookup | **works** | exact then word-based; several matches -> clarification, never a guess |
| Latest position | **works** | tracked-vessels `position_at` 2026-12-15 06:54:57 equals the last fix (38.45506, 15.69577) |
| Historical movement | **works** | 4,869 fixes, 1,921.665 km track, 1,848.397 km endpoints, 5 gaps > 6 h |
| Historical destination | **partial** | dest_changed events carry `{"destination": ...}` (ITGIT, EGEDK, two events 21 ms apart); the newest tracked record (12-15) says ITGIT. No ordering between near-simultaneous events is claimed |
| Vessel events | **works** | 19 events for MSC LEA II matched by exact `vessel_key` |
| AIS gaps | **works** | gaps listed with duration and "missing AIS data, not evidence of intent" |
| Distance / proximity | **partial** | distance works; proximity requires two named vessels and does not trigger on "nearby at compatible times" (`p_mv_nearby_en` failed) |
| Geographic radius / box | **works** | radius and lat/lon range; 0/1/0 counts independently verified in 2.8 |
| Named-area geometry | **not available** | no Red Sea/Suez polygon is shipped: the system asks for a bbox or radius |
| Cross-dataset associations | **partial** | exact identifier events + name-substring leads for sightings; only 1 of 6 cross-dataset questions was correct |
| Vessel identity conflicts | **not in production** | implemented in the 2.8 inventory (`IDENTITY_CONFLICT`), not deployed; the deployed app reports nothing |
| Dataset discovery | **works** | 55 catalogue entries merged with the registry, reasons for not ingested datasets, upstream totals only when known |
| Coverage statements | **dataset-level only** | the inventory says what is ingested; the per-record coverage statement is in the 2.8 inventory, not deployed |
| Numeric aggregations | **partial** | fix counts, min/median/max, per-vessel ranks work; per-kind event counts and observation categories have no handler (`p_st_events_dec_en`, `p_st_categories_en` failed) |

## 2. Identifier handling

* Normalization in the deployed path: a 9-digit regex for MMSI and a 7-digit
  regex for IMO inside the question, then exact string comparison against the
  tracked-vessels table. No check digit, no MMSI structure validation, no
  invalid-value reporting.
* The 2.8 inventory module (`app/ssb/inventory.py`) adds text-preserving MMSI
  (9 digits), IMO check-digit validation, invalid-value retention and
  conflict detection - **not deployed** in 1.0.12.
- Name-only mentions are never merged into identities by the structured path;
  `name_associations` labels them "possible, NOT identity" in the cross-event
  answer. The metadata/document route does not apply that label
  (`p_cd_sightings_en`).
- Source keys: `mmsi:<digits>` (8,649 rows), 0 `imo:` keys, 1 rejected
  `name:VIRUSST` key; no key disagrees with its row's MMSI/IMO.

## 3. Table and SQL routing

* `_table_calc` order: SSB deterministic -> hybrid text retrieval -> rank the
  permitted tables by question terms -> LLM writes JSON SQL -> validator
  (whitelisted tables, read-only, row limit) -> if the result is not useful,
  fall back to text.
* 61 of 100 questions produced SQL. Wrong-table selection is visible where a
  SQL answer was accepted from an unrelated table:
  `p_xl_redsea_ar` (screening guide table, then a refusal),
  `p_ab_news_original_en` (TARANIS documentation table -> "2 news records"),
  `p_ds_total_records_en` (screening guide table -> not found).
* No unrestricted SQL: the validator only accepts the tables offered for that
  question, and execution is read-only.

## 4. Temporal and geographic limitations

* No live feed: "yesterday"/"right now" cannot be answered from the sample;
  the system does not say so (`p_ab_canal_yesterday_en`).
* Periods are parsed from the question (ISO dates, month names with a
  year-disambiguation rule); all timestamps are UTC.
* Geographic work is limited to radius/bbox over stored coordinates; no
  boundary geometry, no PostGIS, no routing.
* Event lists are not guaranteed chronological: the cross-event answer prints
  the matched rows in table order (the profile probe had to sort them).

## 5. Coverage gaps

* Not ingested (live registry): `area_sweeps` 0/75, `vessel_tracks` 0/22,
  `vessel_events/eez_enter` 0/1, GNSS cells/events, flight, drone, thermal,
  market, ship positions, place cache.
* 49 SSB documents are `needs_review` with no chunks; README/DATA_DICTIONARY
  points are excluded by `review_ok` (17 points).
* Upstream totals are known for only some datasets; none are inferred.
* Structured table grants differ by role (`chat_user` 97, `admin` 6,
  `super_admin` 12 after the explicitly requested grant, `ssb` 0).

## 6. Independently reproducible

Every deterministic value in this audit was recomputed from the stored tables
with plain DuckDB/SQL and a local haversine (2.8 verification and this phase):
8,250 fixes, 22 vessels, 1,921.665 km, 1,848.397 km, 5 gaps, 1 fix within 5 km
of 31.9,34.4, 0 within 100 km of 27.5,33.0. No app helper was used to check
itself.
