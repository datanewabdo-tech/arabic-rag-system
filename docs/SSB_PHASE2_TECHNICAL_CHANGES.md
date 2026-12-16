# SSB Phase 2 - technical changes

Development and validation phase after the pilot. No production data was
modified; no full ingestion, no deployment.

## 1. Plausibility and language support

| File | Change |
|---|---|
| `backend/app/ingestion/plausibility.py` | Cyrillic added to the supported scripts (`text_plausibility`, `letter_share`); ZWNJ/ZWJ accepted (Persian/Arabic joiners); docstring states the supported writing systems. |
| `backend/app/ingestion/quality.py` | `_single_script`: a valid word is one written in exactly one supported script (Arabic, Latin or Cyrillic) instead of the Arabic-vs-Latin XOR; the Arabic definite-article heuristic only applies to predominantly Arabic-script, non-Persian/Urdu text (`_arabic_prose`); Markdown inline code spans are ignored by `noisy_token_share` (identifiers are deliberately symbolic, not broken font mapping). |

Nothing was lowered: the mojibake, reversal, presentation-form, noise and
article checks keep their thresholds. Re-assessment of the 55 flagged SSB units:
**51 accepted, 4 still rejected** - one genuinely reversed Arabic text and
three Hebrew Telegram posts (Hebrew is outside the supported scripts).

## 2. Dataset discovery

* `dataset_inventory(session, roles)` in `app/ssb/query.py`: groups the SSB
  documents the user may read by dataset family (observations by kind, vessel
  and naval collections, reports, documentation, structured tables) with record
  counts, languages and the first/last source timestamp. It is computed from the
  document registry - never from a vector-search result and never a hard-coded
  list.
* `_dataset_answer(...)` formats the inventory in Arabic or English, marks that
  these are SAMPLE counts (never upstream totals) and that un-ingested kinds are
  not listed.
* Routing: `_DATASET_HINT` sends dataset questions that mention SSB to the
  `metadata` route, where `_metadata` now tries the deterministic SSB answer
  first.

## 3. Vessel movement-history recognition

`_INTENTS` in `app/ssb/query.py` now recognises English and Arabic variants:
movement/positions/where-was/daily, first/last, how-many positions,
visit/return/previously, gaps plural, proximity. Relative periods
("last 30 days", "آخر 30 يوم") are resolved in `_period` against the vessel's
latest fix; a month with no fixes resolves to the only year in the data and
reports zero fixes instead of asking needlessly.

Vessel resolution (`_find_vessel`) still prefers MMSI (9 digits), IMO (7
digits) and exact names; when no full name matches it now considers distinctive
name words and **asks for clarification** when more than one vessel matches
(e.g. "LIBERTY").

## 4. Corpus-wide vessel statistics

`app/ssb/structured.py`:

* `vessel_aggregates(fixes)`: fix count, unique vessels (by `vessel_key`),
  distinct MMSI, first/last fix, per-vessel counts, max gap per vessel and
  min/median/max distribution.
* `rank_vessels(counts, n, fewest=...)`, `last_seen_by_vessel(fixes)`.

`app/ssb/query.py::_stats_answer` answers, from those aggregates: tracked
vessels, most/fewest fixes, distribution, recent / not-recent positions,
earliest/latest observation, largest reporting gaps and distinct MMSI/IMO.
Every answer states the underlying dataset, the coverage window, the timestamp
field (AIS fix time) and that the values describe the capped sample, not the
upstream SSB system.

## 5. Geographic and proximity intents

* `_coords(question)`: coordinate pairs validated to latitude -90..90 and
  longitude -180..180; bare integer pairs are rejected unless coordinate words are
  present (so a date is never read as a coordinate).
* `_geo_answer(...)`: bounding box (two corner pairs) or radius ("within N km
  of lat, lon") over the readable fixes, optionally limited to one vessel and a
  period. It reports the fix count, distinct vessels, first/last time, the
  requested period and states that no official maritime boundary is inferred.
* Invalid or missing coordinates and named areas without documented geometry
  (Red Sea, Gulf of Suez, Suez Canal, Bab el-Mandeb, Mediterranean) return an
  explicit limitation instead of an invented answer.
* Proximity: two named vessels are compared fix-by-fix with BOTH a time window
  (30 min) and a geodesic distance (2 km); the answer is labelled a possible
  association, never identity.

## 6. Cross-dataset associations

For a resolved vessel, vessel events are matched by the **exact**
`vessel_key`/MMSI, and each event is annotated with the number of AIS fixes
within +/-6 hours. The answer reports events without identifiers and states
that the identifier match is exact while the time-window count is only a
possible association.

## 7. Answer evidence

Structured answers carry: the dataset/table used, records examined, first and
last timestamp, the timestamp field, the requested period, and the sample
limitation. Distance is haversine with the fix count and the straight-line
value; speed uses recorded SOG only with its observation count; gaps report both
ends, the duration and no cause.

## 8. Tests added

| File | Tests |
|---|---|
| `backend/tests/test_quality_scripts.py` | Russian/Ukrainian/Persian/Arabic accepted, Persian not judged by the Arabic article rule, Markdown code spans not noise, mojibake still rejected, Arabic gibberish still flagged |
| `backend/tests/test_ssb_query.py` | dataset inventory formatting (EN/AR/vessel filter), coordinate validation, radius/bbox answers, statistics answers, movement variants, relative periods |
| `backend/tests/test_ssb_structured.py` | vessel aggregates/ranking/last-seen, grid/bbox/radius/nearest, event counts |
| `backend/tests/test_ssb_sample.py` | canonical mapping, CSV export, ParseStage metadata merge |
| `backend/tests/test_ssb_corpus.py` | corpus tag, permission filter, conservative routing |
| `backend/tests/test_review_repair.py` | review_ok repair fixture (dry run, apply, idempotent, restore) |

All new and existing SSB tests pass (42 in the SSB/quality/repair group).
