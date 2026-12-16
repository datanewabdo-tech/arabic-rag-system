# SSB Phase 2 - limitations

Honest account of what the current integration cannot do, what the sample does
not contain, and what remains for later phases. No full ingestion, deployment
or synchronization is included.

## 1. Unsupported questions

| Limitation | Why | What the system does instead |
|---|---|---|
| Named maritime areas (Red Sea, Gulf of Suez, Suez Canal, Bab el-Mandeb, Mediterranean, Egypt EEZ) | the sample ships no boundary geometry and the project forbids inventing polygons | says the boundary is not documented and asks for a bounding box or radius around coordinates |
| Hebrew and other unsupported scripts | supported scripts are Latin, Cyrillic and Arabic (the required languages); Hebrew Telegram posts were the only remaining rejected SSB text | stored as `needs_review`, not indexed - never silently indexed as garbage |
| IMO-only vessel lookup when the vessel record is absent | AIS fixes carry `vessel_key`/MMSI; IMO lives on the vessel records | resolves by MMSI/vessel_key; says so when a vessel cannot be identified |
| Cross-dataset joins beyond `vessel_key`/MMSI | ship sightings and some news records carry only names | exact-identifier joins only; name/time/location matches are labelled *possible associations* |
| Multi-vessel analysis beyond pairwise proximity | not implemented in this phase | pairwise proximity with both time and distance windows |
| Map rendering | no offline map-tile service is guaranteed | returns ordered coordinates/timestamps/GeoJSON-ready data and says no map is shown |

## 2. Missing source data

* **AIS coverage is sparse and uneven**: 8,250 fixes for 22 vessels between
  2026-11-10 and 2026-12-15; only 4 fixes in November, 8,246 in December; the
  busiest hull has 4,869 fixes, several have one. A November movement history is
  therefore answered as a coverage statement, never as a route.
* **No authoritative geometry** for the named maritime areas (see above).
* The sample **caps each kind** (news 20,000 of 226,522 stored, gps 10,000 of
  179,330, ...). Counts in answers are sample counts, never upstream totals.
* Vessel imagery and many upstream fields were excluded from the sample.

## 3. Partial coverage

* The pilot ingested 1,000 of the 66,300 canonical records, 11 reports, 4
  documentation files and 8 structured tables; the full ingestion is gated on
  `GO FULL`.
* 51 of 1,023 pilot versions are `needs_review` (mostly non-Arabic/English
  scripts before the script-support correction, plus Markdown code-span units in
  README/DATA_DICTIONARY). After the correction most would be eligible, but the
  already-ingested versions keep their stored status until re-processed.
* Only the fixes, tracked vessels, vessel events and five more tables are in
  DuckDB; the GeoJSON geometry files are not ingested as tables.

## 4. Known accuracy limitations

* Documentation questions route to `metadata`, where the deterministic dataset
  inventory answers dataset-family questions; other documentation questions are
  answered from document summaries and may be less precise than the README.
* The Arabic definite-article heuristic is skipped for units whose text is
  dominated by a non-Arabic header (mixed provenance header + Arabic body).
* Reports embed images; their descriptions come from the CPU vision model and
  are slow, so image-heavy reports take a long time to ingest.
* Short Arabic headlines without "ال" can still be flagged by the article
  heuristic (calibration was on prose).

## 5. Outstanding work

1. Full sample ingestion after `GO FULL` (and a decision on re-processing the
   `needs_review` versions).
2. Deploying the SSB code to the running image (`DEPLOY`).
3. Remaining deterministic intents: grid concentration, multi-vessel joins,
   richer cross-dataset matching.
4. A dedicated SSB user/group model (recorded as a future enhancement; the
   current phase keeps the existing permission infrastructure).
5. A map frontend for tracks and geometries.
6. Live SSB synchronization (explicitly out of scope; upstream remains the
   system of record).
