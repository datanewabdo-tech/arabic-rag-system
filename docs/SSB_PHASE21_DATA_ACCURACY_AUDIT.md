# SSB Phase 2.1 - data accuracy audit

Read-only audit of the AIS, vessel-identity and geographic numbers. Every value
below was recomputed independently from the SSB source files with plain Python
(`csv`/`json`/`math` only, script `tmp_audit_source.py`, not application code),
then compared with the application's recorded outputs.

Source: `D:\Rag project\CHINA\SSB-RAG-Sample` (`vessels/fixes.csv`,
`vessels/tracked-vessels.jsonl`, `vessels/events.jsonl`).
Application outputs: `eval/ssb/results/ssb_eval_phase2_final.json` and the
independent run `ssb_eval_audit.json` (22/22, executed 2026-12-16 during this
audit with the code at `e9e6b0f`).

## 1. AIS fixes (independent computation)

| Quantity | Independent value | Application value | Verdict |
|---|---|---|---|
| Fix rows | 8,250 | 8,250 ("8250 AIS fixes") | MATCH |
| Vessels (`vessel_key`) | 22 | 22 | MATCH |
| Distinct MMSI in fixes | 22 | 22 | MATCH |
| Date range | 2026-11-10T23:01:49Z .. 2026-12-15T06:54:57Z | same (UTC, to the minute) | MATCH |
| Fixes by month | 2026-11: 4; 2026-12: 8,246 | November movement answered as "No AIS fixes" for the tested vessel | MATCH in spirit (see §3) |
| Per-vessel min / median / max | 1 / 51.0 / 4,869 | 1 / 51.0 / 4,869 | MATCH |
| Top vessels | 636018325: 4,869; 311000246: 1,102; 636026995: 757 | same names and counts | MATCH |
| SOG observations | 7,914 (min 0.0, max 20.4 kn) | per-vessel SOG with observation counts | MATCH |

Methodological note: an initial one-liner of mine printed median 53; that was the
upper-middle element for an even count, not the median. The true median
(average of 49 and 53) is 51.0, which the application reports. The application
is correct; my first quick calculation was not.

## 2. Movement history (MSC LEA II, December 2026)

| Quantity | Independent value | Application value | Verdict |
|---|---|---|---|
| Fixes | 4,869 | 4,869 | MATCH |
| Distance along track (haversine) | 1,921.665 km | 1,921.665 km | MATCH |
| Straight line (endpoints) | (not printed by the app) | 1,848.397 km | n/a |
| First position | 2026-12-02T18:07:25Z, 31.88310, 34.42764 | same | MATCH |
| Last position | 2026-12-15T06:54:57Z, 38.45506, 15.69577 | same | MATCH |
| Gaps > 6 h | 5 (233.4, 9.0, 9.0, 16.0, 15.9 h) | "Gaps over 6 h between fixes: 5" | MATCH |

The application states the method (haversine over consecutive fixes), the fix
count and that a sparse track is not a complete route; gaps carry no cause.
Independent check of the "sparse" label: the track has a 233.4 h gap, so the
label is justified.

## 3. Sparse coverage (November)

* Only 4 fixes exist in November across all 22 vessels; MSC LEA II has none.
* The application answers "No AIS fixes are available for this vessel in the
  requested period." - correct, and it does not fabricate a route.
* No statement in the application output claims that a vessel stopped moving
  or switched off its transponder.

## 4. Vessel identity

| Quantity | Independent value | Application value | Verdict |
|---|---|---|---|
| Tracked vessel records | 24 | 24 | MATCH |
| Distinct MMSI in the vessel table | **23** | "Distinct MMSI: 22" | **MISMATCH in wording** |
| Distinct IMO in the vessel table | 23 | 23 | MATCH |
| Vessels with AIS fixes | 22 | 22 | MATCH |

The application's sentence is "Tracked vessel records: 24; 22 of them have AIS
fixes in the sample. Distinct MMSI: 22; distinct IMO: 23." The 22 is the number
of distinct MMSI **in the fixes**, but the sentence does not say so, and the
tracked-vessel table actually has 23 distinct MMSI (24 records, one MMSI
shared). This is a wording/evidence defect, not a wrong calculation: the fix
universe really has 22 MMSI. Recommendation: label the figures
("22 with AIS fixes", "23 in the vessel table") and strengthen
`stats_tracked_en` to check the labels, not just the bare numbers.

## 5. Geographic filtering

| Query | Independent value | Application value | Verdict |
|---|---|---|---|
| Fixes within 5 km of 31.9, 34.4 | 1 fix, 1 vessel | "1 AIS fixes from 1 vessels" | MATCH |
| Fixes in box lat 9..11, lon 19..21 | 0 | (function unit-tested; no live item) | n/a |
| Haversine | 1 deg latitude = 111.2 km (checked in unit test) | same formula | MATCH |

Coordinate validation rejects latitude 190 and accepts 27.5, 33.0 (unit tests
and the live `geo_invalid_en` item). Questions naming the Red Sea or another
named area receive an explicit "no documented boundary" answer rather than an
invented region.

## 6. Vessel events

| Quantity | Independent value | Application value | Verdict |
|---|---|---|---|
| Vessel events in the sample | 376 | 376 (19 matched for MSC LEA II by exact key) | MATCH |
| `ais_gap` events | 197 | 197 | MATCH |

The cross-dataset answer labels the identifier match as exact and the
time-window AIS count as only a possible association.

## 7. Summary

Of the checked values, every computed number matches the source except the
single ambiguous "Distinct MMSI: 22" sentence (§4), which is a labelling issue
rather than an arithmetic error. No fabricated positions, speeds, distances,
causes or identities were found in the audited answers.
