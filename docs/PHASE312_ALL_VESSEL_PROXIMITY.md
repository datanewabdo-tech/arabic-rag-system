# Phase 3.1.2B - bounded all-vessel proximity discovery

## 1. Modes

| Mode | Trigger | Behaviour |
|---|---|---|
| Named-vessel | two or more vessels identified in the question | existing deterministic pairwise comparison (unchanged) |
| All-vessel discovery | proximity wording with fewer than two named vessels | bounded search over AIS fixes; if one vessel is named, pairs are restricted to it |

No ship-sightings, reports, map-events or other datasets are joined.

## 2. Controls (all configurable in `Settings`)

| Setting | Default | Enforced by |
|---|---|---|
| `SSB_PROXIMITY_WINDOW_HOURS` | 24 | default window, ending at the last fix |
| `SSB_PROXIMITY_MAX_WINDOW_HOURS` | 168 | a longer request is clamped and the answer says so |
| `SSB_PROXIMITY_DELTA_MINUTES` | 30 | maximum time difference |
| `SSB_PROXIMITY_RADIUS_KM` | 2 | distance threshold |
| `SSB_PROXIMITY_MAX_RESULTS` | 20 | result cap |
| `SSB_PROXIMITY_MAX_CANDIDATES` | 200,000 | candidate-pair cap; the answer says when it is reached |

The question can override distance ("50 km"), time difference ("within 100
minutes") and window ("last 72 hours", a date period); values are bounded by
the settings. Times are UTC. Rows without a timestamp, without a valid MMSI or
with impossible coordinates are skipped.

## 3. Algorithm

Fixes are sorted by (time, vessel key). A monotone sliding time window generates
candidate pairs; only those are distance-checked with haversine. Pairs are
keyed by the sorted vessel-pair and the closest (then earliest) observation is
kept, so the result is deterministic and duplicate-free. No spatial index or new
dependency is needed at this data size.

## 4. Output

Every answer states `POSSIBLE ASSOCIATION - NOT CONFIRMED`, the search window,
the time and distance thresholds, the candidate and matching counts, and per
pair: vessel A/B with MMSI when valid, both timestamps, minutes and km. It ends
with the explicit caveat that proximity is not proof that vessels met,
communicated, travelled together or are the same vessel, and that positions are
not necessarily simultaneous.

## 5. Measured results (production fixes, read-only)

| Request | Candidates | Pairs | Time |
|---|---|---|---|
| default (24 h, 30 min, 2 km) | 1,028 | 0 | 0.63 s |
| last 72 h, 100 min, 50 km | 4,718 | 0 | 0.18 s |
| last 72 h, 120 min, 500 km | 4,960 | 1: LIBERTY PROMISE / SEAPEAK CREOLE, 120 min, 171.603 km | 0.2 s |

Zero matches at realistic thresholds is an honest result for 22 vessels spread
over a wide area, not a failure: the mechanism finds pairs when the thresholds
admit them.

## 6. Tests

`backend/tests/test_phase312_proximity.py` (16 tests): pair found, no pairs,
simultaneous, near maximum time difference, outside window, outside distance,
invalid coordinates, missing timestamps, duplicate pairs, focus vessel, max
results and candidate cap, invalid MMSI, parameter clamping, English and Arabic
labelled output, no-fixes/no-pairs text.

## 7. Limitations

* Sliding window + distance without a spatial index: fine at 8,250 fixes, the
  cap protects larger data.
* The default 24-hour window can miss older pairs; the answer always shows the
  window.
* A 50 km default radius is never assumed: without a radius the configured 2 km
  applies and is stated.
