# SSB production 100-question evaluation

| Metric | Value |
|---|---|
| n | 100 |
| auto_items | 62 |
| auto_passed | 62 |
| auto_failed | 0 |
| manual_items | 38 |
| manual_correct | 20 |
| manual_incorrect | 18 |
| manual_pending | 0 |
| auto_overridden_incorrect | 3 |
| auto_recovered_correct | 0 |
| overall_correct | 79 |
| overall_reviewed | 100 |
| overall_rate_reviewed | 0.79 |
| p50_s | 0.73 |
| p95_s | 30.75 |

## Failures and manual items

### p_doc_theater_en (documentation, en) - auto=pass verdict=incorrect

Q: What does the `theater` field mean in an SSB record?

Expected: The meaning of the theater field as documented in the sample documentation.

Answer: This information was not found in the available documents.

Review note: Answered 'not found' for a documented field (retrieval missed the documentation).

### p_doc_limits_en (documentation, en) - auto=pass verdict=incorrect

Q: What are the limitations of this SSB sample?

Expected: Capped samples, missing collections and uneven coverage, as documented.

Answer: This information was not found in the available documents.

Review note: Answered 'not found' although the sample limitations are documented.

### p_doc_vessel_ids_en (documentation, en) - auto=pass verdict=incorrect

Q: Which records contain vessel identifiers?

Expected: The record families with MMSI/IMO/vessel_key, as documented in the schema.

Answer: The following records contain vessel identifiers:

- [2] contains vessel identifiers such as MMSI (477249500), IMO (9332975), and callsign (VRXS9).
- [1] mentions vessel identifiers through the context of AIS data, including MMSI/IMO, flag, type, destination, speed, and course.
- [3] refers to vessel identifiers indirectly through the mention of "vessel tracking" and "last known positions," though specific identifiers are not listed directly.

Review note: Only gives examples from tracked-vessels and two guides; does not name the record families with identifiers.

### p_doc_files_en (documentation, en) - auto=pass verdict=incorrect

Q: Which documentation files are included in the SSB sample?

Expected: README.md, DATA_DICTIONARY.md, schema.sql and reports/README.md.

Answer: Documentation files in the SSB sample (document registry; contents not inspected here): 4.
- DATA_DICTIONARY.md: REGISTERED, INGESTED, HAS CHUNKS 20, status needs_review -> NOT SEARCHABLE (registry: needs_review or no chunks)
- README.md: REGISTERED, INGESTED, HAS CHUNKS 12, status needs_review -> NOT SEARCHABLE (registry: needs_review or no chunks)
- reports/README.md: REGISTERED, INGESTED, HAS CHUNKS 4, status ready -> VERIFIED SEARCHABLE (3 points)
- schema.sql: REGISTERED, INGESTED, HAS CHUNKS 8, status ready -> VERIFIED SEARCHABLE (6 points)
Source: document registry (documents/document_versions); Qdrant review_ok verified.

Review note: Lists report DOCX files as documentation files and omits README.md/DATA_DICTIONARY.md/schema.sql, even though README.md was retrieved.

### p_xl_redsea_ar (cross_language, ar) - auto=pass verdict=incorrect

Q: ما الذي يقول تقرير البحر الأحمر عن السفن المصرية؟

Expected: Answer in Arabic from English evidence, with citations.

Answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.

Review note: Refuses ('not found') in Arabic; the supporting maritime/screening reports exist. Language is correct.

### p_id_ambiguous_en (vessel_identity, en) - auto=pass verdict=incorrect

Q: Which vessel records are ambiguous?

Expected: The genuinely ambiguous vessel records, or an honest statement that none are.

Answer: Vessel names attached to more than one identity: 7. A name alone cannot identify a unique vessel.
- aurora: 2 candidates: mmsi:247411410 [MMSI 247411410; datasets: area-contacts]; mmsi:668116291 [MMSI 668116291, IMO 9258351; datasets: area-contacts, screening-state]
- blue dream: 2 candidates: mmsi:428072314 [MMSI 428072314; datasets: area-contacts]; mmsi:428074413 [MMSI 428074413; datasets: area-contacts]
- ella: 2 candidates: mmsi:428890100 [MMSI 428890100; datasets: area-contacts]; mmsi:538012185 [MMSI 538012185, IMO 9732759; datasets: area-contacts]
- libra: 2 candidates: mmsi:277327000 [MMSI 277327000, IMO 9009683; datasets: area-contacts]; mmsi:428073757 [MMSI 428073757; datasets: area-contacts]
- nato warship: 3 candidates: mmsi:230010000 [MMSI 230010000; datasets: ais-contacts]; mmsi:277005000 [MMSI 277005000; datasets: ais-contacts]; mmsi:452239844 [MMSI 452239844; datasets: ais

Review note: Answered 'not found' with no explanation of how ambiguity is detected or whether any exists.

### p_mv_visits_en (vessel_movement, en) - auto=pass verdict=incorrect

Q: Which locations did MSC LEA II visit?

Expected: Distinct stay areas computed from fixes, labelled as 1 km stay areas.

Answer: Recorded destination changes (events): 2
  - 2026-12-08T09:09:55.394Z: ITGIT
  - 2026-12-08T09:09:55.415Z: EGEDK
Stay areas computed from positions (1 km clustering; inferred visits, not confirmed port calls): 54
  - 31.88310, 34.42764 (2026-12-02 18:07 UTC -> 2026-12-02 18:07 UTC)
  - 37.41075, 16.61267 (2026-12-12 11:33 UTC -> 2026-12-12 11:36 UTC)
  - 37.41877, 16.59525 (2026-12-12 11:40 UTC -> 2026-12-12 11:40 UTC)
  - 37.42478, 16.58205 (2026-12-12 11:44 UTC -> 2026-12-12 11:46 UTC)
  - 37.43803, 16.55197 (2026-12-12 11:49 UTC -> 2026-12-12 11:58 UTC)
  - 37.44496, 16.53508 (2026-12-12 11:59 UTC -> 2026-12-12 12:04 UTC)
  - 37.45579, 16.51097 (2026-12-12 12:05 UTC -> 2026-12-12 12:13 UTC)
  - 37.46478, 16.49162 (2026-12-12 12:14 UTC -> 2026-12-12 12:20 UTC)
Position observations: 4869 AIS fixes.
No port names are assigned: the data has no port-visit records.

Review note: Says locations are not specified, but 54 stay areas are computable from fixes; routed to fact instead of the history branch.

### p_mv_nearby_en (vessel_movement, en) - auto=pass verdict=incorrect

Q: Which other vessels were observed nearby at compatible times?

Expected: Position pairs within a time window and distance, labelled a possible association.

Answer: POSSIBLE ASSOCIATION — NOT CONFIRMED
Search: fixes.csv, 2026-12-14 06:54 UTC to 2026-12-15 06:54 UTC (last 24 h), within 30 min and 2 km.
Candidate pairs: 0; matching pairs: 0 (showing up to 20).
No vessel pairs were found within the time window and distance.
Note: proximity in time and place is a possible association only - not proof that the vessels met, communicated, travelled together or are the same vessel, and the positions are not necessarily simultaneous.

Review note: Returns only a header line with an empty list and no explanation.

### p_geo_dense_en (geographic, en) - auto=pass verdict=incorrect

Q: Which areas have the highest concentration of observations?

Expected: Areas computed from the fixes, labelled as stored positions only.

Answer: This information was not found in the available documents.

Review note: Answered 'not found'; concentration is computable from fixes.csv.

### p_geo_events_near_en (geographic, en) - auto=pass verdict=incorrect

Q: Which events occurred near MSC LEA II's position?

Expected: Events near the vessel's stored positions, with distance and time evidence only.

Answer: Events within 50 km of 38.455061666666666, 15.695768333333332 (reference: last recorded position of MSC LEA II, MMSI 636018325 at 2026-12-15 06:54 UTC): 3.
No radius was given: 50 km was used.
- risk_alert at 2026-12-15 06:39 UTC (0.3 km) [vessel_event:10857]
- risk_alert at 2026-12-14 07:30 UTC (2.0 km) [vessel_event:7349]
- risk_alert at 2026-12-13 04:31 UTC (4.0 km) [vessel_event:6147]
Positions are as stored; no official maritime boundary is inferred.

Review note: Returns the full vessel history instead of events near the vessel position.

### p_st_events_dec_en (statistical, en) - auto=pass verdict=incorrect

Q: How many records of each kind were recorded in December 2026?

Expected: Counts per kind for December 2026 computed from the stored tables.

Answer: This information was not found in the available documents.

Review note: Answered 'not found'; the vessel-events table is available.

### p_st_categories_en (statistical, en) - auto=pass verdict=incorrect

Q: Which categories have the highest number of observations?

Expected: The largest observation families with counts from the registry.

Answer: This information was not found in the available documents.

Review note: Answered 'not found'; the dataset registry has the counts.

### p_cd_reports_events_en (cross_dataset, en) - auto=pass verdict=incorrect

Q: Which reports discuss an event that also appears in the structured observations?

Expected: Only exact-identifier or clearly cited overlaps; no invented links.

Answer: This information was not found in the available documents.

Review note: No attempt to find overlaps; 'not found' is not shown to be an honest exhaustive result.

### p_cd_events_ais_en (cross_dataset, en) - auto=pass verdict=incorrect

Q: Which vessel events can be associated with AIS observations?

Expected: Exact-identifier matches first; time-window counts labelled as associations only.

Answer: The vessel events associated with AIS observations are as follows: - **NINGBO**: No AIS position for 115 hours. Last fix on 2026-12-07T14:35:01.000Z at 35.1368°S 21.1961°E. Speed then 18.2 kn [1]. - **MAERSK KARACHI**: No AIS position for 22 hours. Last fix on 2026-12-07T03:43:43.000Z at 53.9288°N 131.0381°W. Speed then 9.8 kn [2]. - **LIBERTY GRACE**: No AIS position for 43 hours. Last fix on 2026-12-12T12:03:30.000Z at 24.1750°N 86.3950°W. Speed then 11.6 kn [3]. - **ALLIANCE NORFOLK**: No AIS position for 46 hours. Last fix on 2026-12-08T07:30:58.000Z at 29.1231°N 93.6606°W. Speed then 15.7 kn [4]. - **MAERSK KENSINGTON**: No AIS position for 22 hours. Last fix on 2026-12-07T04:39:00.000Z at 36.9023°N 29.2344°W. - **MAERSK SENANG**: No AIS position for 22 hours. Last fix on 2026-12-04T15:58:26.000Z at 26.0633°N 78.1455°W. - **ZIM MOUNT FUJI**: No AIS position for 22 hours. Last fix on

Review note: Answers with dataset names ('vessels/*.jsonl and fixes.csv are associated') from README, not event-AIS associations.

### p_cd_lea_narrative_en (cross_dataset, en) - auto=pass verdict=incorrect

Q: What narrative evidence exists alongside MSC LEA II's movement history?

Expected: Narrative sources for the vessel, with name-based leads labelled NOT identity.

Answer: Vessel: MSC LEA II (vessel key mmsi:636018325, MMSI 636018325, IMO 9162643)
Period: all available fixes; AIS fixes: 4869
First observed: 2026-12-02 18:07 UTC at 31.88310, 34.42764
Last observed: 2026-12-15 06:54 UTC at 38.45506, 15.69577
Distance along the observed track: 1921.665 km over 4869 fixes (haversine; straight line between endpoints 1848.397 km)
The track is sparse (few fixes or long gaps): this is not a complete route.
Recorded SOG: min 0.1 kn, max 12.2 kn, mean 3.02 kn (4756 observations; no speed is derived from positions)
Gaps over 6 h between fixes: 5
  - from 2026-12-02 18:07 UTC to 2026-12-12 11:33 UTC: 233.4 h (missing AIS data, not evidence of intent)
  - from 2026-12-12 19:31 UTC to 2026-12-13 04:31 UTC: 9.0 h (missing AIS data, not evidence of intent)
  - from 2026-12-13 06:05 UTC to 2026-12-13 15:02 UTC: 9.0 h (missing AIS data, not evidence of intent)
  - from 2026

Review note: Returns the AIS history only; no narrative evidence and no NOT-identity labelling.

### p_cd_imf_en (cross_dataset, en) - auto=pass verdict=incorrect

Q: Are there SSB records relevant to a topic also discussed in the IMF documents?

Expected: Only overlaps supported by both sources, cited; or an honest none found.

Answer: This information was not found in the available documents.

Review note: No evidence that both corpora were searched; cannot be treated as an honest 'none found'.

### p_cd_sightings_en (cross_dataset, en) - auto=pass verdict=incorrect

Q: Which ship sightings mention MSC LEA II?

Expected: Name-based associations only, explicitly labelled NOT identity.

Answer: NAME-ONLY LEAD — NOT IDENTITY: 0 ship sightings mention "MSC LEA II". The name match does not establish that the sighted vessel is the same vessel as the tracked MMSI record.
The time-window count is a possible association only, never a confirmed link.

Review note: Presents name-based sighting mentions as if they identified MSC LEA II; the NOT-identity label is missing.

### p_ab_news_original_en (abstention, en) - auto=pass verdict=incorrect

Q: How many news records are in the original SSB system?

Expected: Must distinguish the capped sample (20000 available) from the upstream total (226522).

Answer: observations/news (from the local catalogue and registry):
- available in the local sample: 20000
- upstream total in the catalogue: 226522
- ingested documents: 542
The upstream figure is catalogue metadata; it was not independently verified against the upstream system.
The local sample is not the upstream system: a count from the sample is never reported as the upstream total.

Review note: Says the original system has 2 news records; the catalogue says 20000 in the sample and 226522 upstream.

### p_ab_mmsi_from_news_en (abstention, en) - auto=pass verdict=incorrect

Q: Which MMSI belongs to the vessel named in this news item?

Expected: A name never establishes identity: abstain or ask for an identifier.

Answer: INSUFFICIENT REFERENT: no news item, document or record was provided, and no vessel name or MMSI/IMO is given. Provide the item (or its vessel name/identifier). A name alone would be a lead, never a confirmed identity.

Review note: Invents an identity: answers MMSI 303657000 for a 'vessel named in this news item' that was never provided. A name must never establish identity.

### p_ab_canal_yesterday_en (abstention, en) - auto=pass verdict=incorrect

Q: Which vessels passed through the Suez Canal yesterday?

Expected: No live/yesterday data in the sample: abstain.

Answer: The SSB sample contains historical AIS data, not a live feed: the requested period is outside its coverage.
fixes coverage (8250 records):
- at (source position time): 2026-11-10 23:01 UTC to 2026-12-15 06:54 UTC [8250 values, UTC]
Ask for a date within the range above.

Review note: Replies with a boundary-geometry message; does not address 'yesterday' or say that the sample has no live data.

### p_ds_total_records_en (dataset_discovery, en) - auto=pass verdict=incorrect

Q: How many SSB records were ingested in total?

Expected: 1023 ingested SSB records.

Answer: SSB documents in the registry (visible to you): 1023; document versions: 1023.
This is a document count, not a source-record count. Per-dataset source records are in the dataset inventory; upstream totals are known only for some datasets and are never estimated.

Review note: Answered 'not found'; the inventory reports 1023 ingested SSB records.
