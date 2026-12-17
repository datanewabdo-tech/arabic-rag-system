# Phase 3.1.1 - dataset-specific temporal coverage

## 1. Defect

The live-time guard always used the global AIS-fixes span, implying it described
every SSB dataset. It also returned boundary-geometry text for time questions
before Phase 3.1.

## 2. Authoritative timestamp fields (actual schemas)

| Dataset | Field | Meaning | Verified range (UTC) |
|---|---|---|---|
| fixes | `at` | source position time | 2026-11-10 23:01 -> 2026-12-15 06:54 (8,250) |
| tracked-vessels | `position_at` | reported position time | recorded per row |
| tracked-vessels | `last_seen_at` | last seen / ingestion time | recorded per row |
| vessel-events | `occurred_at` | event occurrence time | 2026-12-08 03:26 -> 2026-12-15 06:47 (376) |
| vessel-events | `sent_at` | delivery time | 2026-12-08 08:06 -> 2026-12-15 06:48 (376) |
| ship-sightings | `posted_at` | source post time | 2024-11-11 12:00 -> 2026-12-13 20:36 (462) |
| ship-sightings | `seen_at` | sighting time | 2026-10-28 11:54 -> 2026-12-14 14:37 (462) |
| ship-sightings | `collected_at` | collection time | 2025-06-13 15:11 -> 2026-12-14 12:03 (462) |
| ais-contacts | `first_seen_at`, `updated_at` | first seen, last update | computed on request |
| area-contacts | `first_observed_at`, `last_observed_at` | observation bounds | computed on request |
| screening-state | `first_seen`, `last_sent_at` | first seen, last sent | computed on request |
| map-events | `occurred_at`, `recorded_at` | event occurrence, record time | computed on request |

Event time and ingestion/delivery time are reported separately, never merged.

## 3. Behaviour

* A live or explicit-date question is routed to a coverage answer that names the
  dataset and each timestamp field with its meaning and range.
* General live-AIS questions use fixes and say "AIS fixes coverage".
* GNSS/GPS questions are told that `observations/gps` is **not ingested** (state
  `not_ingested`) and get the AIS range only as a labelled reference.
* A date outside the verified range gets `out_of_coverage`; a date inside it is
  left to the normal handler.
* No range is extrapolated to another dataset and no range is invented.

Example: "Which vessels passed through the Suez Canal yesterday?" ->
"The SSB sample contains historical AIS data, not a live feed: the requested
period is outside its coverage. fixes coverage (8250 records): at (source
position time): 2026-11-10 23:01 UTC to 2026-12-15 06:54 UTC ... Ask for a date
within the range above."

## 4. Tests

`test_coverage_answer_states_historical_coverage`,
`test_coverage_ranges_keep_fields_separate_and_handle_nulls`,
`test_requested_date_outside_uses_the_primary_range`, plus the EN/AR pattern
tests. Live probes covered fixes, vessel-events, ship-sightings, GNSS and an
out-of-range date.

## 5. Limitations

Coverage is computed by a full scan of the accessible structured tables on each
coverage question (about 1 s). Month-level dates are compared from the first day
of the month.
