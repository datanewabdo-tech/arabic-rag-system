# Phase 3.1 - cross-dataset join design (not implemented)

Inspection only. No join was added; this waits for separate approval.

## 1. Available identifiers and relationships (actual tables)

| Dataset (rows) | Identifier fields | Time | Position |
|---|---|---|---|
| fixes (8,250) | `vessel_key` (`mmsi:<n>`), `mmsi` | `at` | lat/lon |
| tracked-vessels (24) | `key` (`mmsi:<n>`), `mmsi`, `imo`, `name`, `callsign` | `position_at`, `last_seen_at` | lat/lon |
| vessel-events (376) | `vessel_key`, `id`, `dedupe_key`, `kind`, `meta` | `occurred_at`, `sent_at` | lat/lon (some kinds) |
| ship-sightings (462) | `ship` (name), `hull`, `id` | `posted_at`, `seen_at` | lat/lon |
| ais-contacts (38) | `mmsi`, `imo`, `name`, `callsign`, `id` | `first_seen_at` | lat/lon |
| area-contacts (758) | `mmsi`, `imo`, `name`, `callsign`, `id` | `seen`, `first_observed_at`, `last_observed_at` | lat/lon |
| screening-state (61) | `mmsi`, `id` | `first_seen` | - |
| map-events (5,671) | none | `occurred_at` | lat/lon |
| reports / observation documents | text only | text | text |

## 2. Joins that can be exact

| Join | Key | Evidence |
|---|---|---|
| fixes <-> tracked-vessels | MMSI (or `vessel_key`) | 22 of 24 tracked vessels have fixes; all fixes keys are in tracked-vessels |
| fixes <-> vessel-events | MMSI via `vessel_key` | 23 event keys, all present in tracked-vessels or fixes |
| tracked-vessels <-> ais/area-contacts | MMSI | contacts carry 818 MMSI; overlaps measured |
| tracked-vessels <-> screening-state | MMSI | 61 screening MMSI |
| contacts <-> contacts | MMSI and IMO | 4 IMO shared by two MMSI (conflict, not a join) |
| vessel-events <-> fixes | MMSI + time window | a temporal **association**, not a link |

## 3. Name-only leads (never identity)

* ship-sightings `ship` -> tracked-vessels `name`: 250 distinct sighting names;
  exact name matches are possible leads, labelled `NOT identity`.
* map-events `place` -> nothing structured: place names only.
* report/observation text -> anything: document evidence only.

## 4. Missing fields and datasets

* Sightings have no MMSI/IMO (hull numbers are not globally resolvable here).
* Map events have no vessel field at all (5,671 rows).
* Reports are text; no extracted entity table exists for them.
* Not ingested: `vessel_tracks/` (22), `vessel_events/eez_enter` (1),
  `area_sweeps/` (75), GNSS/flight/thermal/drone/market/ship positions.
* No port-visit records; destinations exist only as events/current field.

## 5. Duplicates, conflicts and ambiguity

* 4 IMO values on two MMSI each: `9046083`, `9175078`, `9247431`, `9318400`.
* 7 names shared by several identity components (`aurora`, `libra`, `ramus`,
  `venus`, `sanity`, `blue dream`, `nato warship`).
* 2 MMSI shorter than 9 digits, 15 invalid IMO values.
* `ship_sightings/discovered` and `fleet` are one physical table; `vessel_events/*`
  one physical table - catalogue entries must not be summed.

## 6. Proposed minimal deterministic design

```
associate(subject: Vessel, records, window_hours=6) -> list[Association]
    EXACT_IDENTIFIER: same valid MMSI or IMO (confirmed link)
    TIME_WINDOW:        same subject, record within window (association only, count)
    NAME_LEAD:          normalized name equality (possible, NOT identity)
```

Each `Association` carries: subject identity id, dataset, record id, source
document/version, timestamp, evidence type, matched value, distance/time when
applicable, and a label from
`CONFIRMED IDENTIFIER LINK | POSSIBLE ASSOCIATION - NOT CONFIRMED | NAME-ONLY LEAD - NOT IDENTITY`.
Output is paginated, permission filtered with the existing document roles, and
never merges identities.

## 7. Targeted evaluation proposal

10-15 questions with expected deterministic outcomes computed from the tables:
exact MMSI between events and fixes; IMO across contacts; a name that exists in
sightings only (must stay a lead); a conflicting IMO (must list both MMSIs); a
vessel in 4 datasets; an event with no vessel key; a map event (no vessel);
an un-ingested dataset question (coverage statement). Metrics: exact
association precision/recall, label correctness (0 false identity promotions),
provenance completeness, and abstention on unjoinable records.
