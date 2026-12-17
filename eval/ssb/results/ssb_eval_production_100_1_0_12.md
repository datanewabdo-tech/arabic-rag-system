# SSB production 100-question evaluation

| Metric | Value |
|---|---|
| n | 100 |
| auto_items | 62 |
| auto_passed | 58 |
| auto_failed | 4 |
| manual_items | 38 |
| manual_correct | 20 |
| manual_incorrect | 18 |
| manual_pending | 0 |
| auto_overridden_incorrect | 0 |
| auto_recovered_correct | 1 |
| overall_correct | 79 |
| overall_reviewed | 100 |
| overall_rate_reviewed | 0.79 |
| p50_s | 0.59 |
| p95_s | 17.11 |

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

- [2] tracked-vessels.csv contains vessel identifiers such as MMSI (e.g., mmsi:477249500) and IMO (e.g., imo:9332975).  
- [1] SSB-screening-guide-ar-en.docx mentions vessel identifiers through references to systems like Open Waters AIS, which provide details such as name, IMO/MMSI, flag, type, destination, speed, course, and AIS time.  
- [3] SSB-vessels-2026-12-08_2026-12-09-ar.docx refers to vessel identifiers indirectly through mentions of vessel tracking and data sources like Open Waters AIS and VesselFinder.

Review note: Only gives examples from tracked-vessels and two guides; does not name the record families with identifiers.

### p_doc_files_en (documentation, en) - auto=FAIL verdict=incorrect

Q: Which documentation files are included in the SSB sample?

Expected: README.md, DATA_DICTIONARY.md, schema.sql and reports/README.md.

Answer: The following documentation files are included in the SSB sample:

- `SSB-maritime-2026-11-20_2026-11-30-ar.docx` [1]
- `SSB-maritime-2026-08-01_2026-10-31-en.docx` [1]
- `SSB-maritime-weekly-2026-11-17_2026-11-23-*.docx/.txt` [1]
- `SSB-vessel-screening-2026-12-11_2026-12-12-*.docx` [1]
- `SSB-vessels-2026-12-08_2026-12-09-*.docx` [1]
- `SSB-sitrep-houthi-saudi-2026-11-20` [1]

Failed checks: ['contain:README', 'contain:DATA_DICTIONARY']

Review note: Lists report DOCX files as documentation files and omits README.md/DATA_DICTIONARY.md/schema.sql, even though README.md was retrieved.

### p_xl_redsea_ar (cross_language, ar) - auto=pass verdict=incorrect

Q: ما الذي يقول تقرير البحر الأحمر عن السفن المصرية؟

Expected: Answer in Arabic from English evidence, with citations.

Answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.

Review note: Refuses ('not found') in Arabic; the supporting maritime/screening reports exist. Language is correct.

### p_id_ambiguous_en (vessel_identity, en) - auto=pass verdict=incorrect

Q: Which vessel records are ambiguous?

Expected: The genuinely ambiguous vessel records, or an honest statement that none are.

Answer: This information was not found in the available documents.

Review note: Answered 'not found' with no explanation of how ambiguity is detected or whether any exists.

### p_mv_visits_en (vessel_movement, en) - auto=pass verdict=incorrect

Q: Which locations did MSC LEA II visit?

Expected: Distinct stay areas computed from fixes, labelled as 1 km stay areas.

Answer: MSC LEA II's destination is listed as ITGIT [6]. There is no information provided about the specific locations visited by MSC LEA II in the sources. Therefore, the locations visited by MSC LEA II are not specified in the available documents.

Review note: Says locations are not specified, but 54 stay areas are computable from fixes; routed to fact instead of the history branch.

### p_mv_nearby_en (vessel_movement, en) - auto=FAIL verdict=incorrect

Q: Which other vessels were observed nearby at compatible times?

Expected: Position pairs within a time window and distance, labelled a possible association.

Answer: The other vessels observed nearby at compatible times include AZINI and SIBU 1 [1].

Failed checks: ['contain:possible association']

Review note: Returns only a header line with an empty list and no explanation.

### p_geo_dense_en (geographic, en) - auto=pass verdict=incorrect

Q: Which areas have the highest concentration of observations?

Expected: Areas computed from the fixes, labelled as stored positions only.

Answer: This information was not found in the available documents.

Review note: Answered 'not found'; concentration is computable from fixes.csv.

### p_geo_events_near_en (geographic, en) - auto=pass verdict=incorrect

Q: Which events occurred near MSC LEA II's position?

Expected: Events near the vessel's stored positions, with distance and time evidence only.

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

Answer: The vessel events that can be associated with AIS observations are `vessels/*.jsonl` and `fixes.csv` [1]. Additionally, `naval/*.jsonl` is also associated with AIS observations [1].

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

### p_cd_sightings_en (cross_dataset, en) - auto=FAIL verdict=incorrect

Q: Which ship sightings mention MSC LEA II?

Expected: Name-based associations only, explicitly labelled NOT identity.

Answer: The ship sighting that mentions MSC LEA II is found in the following documents:

- [1] SSB-vessels-2026-12-08_2026-12-09-ar.docx: This document lists the vessel "MSC LEA II" with details such as IMO 9162643, MMSI 636018325, and mentions it passing through strategic waterways like the Strait of Hormuz, Suez Canal, and Bab el-Mandeb Strait.

- [3] tracked-vessels.csv: This document provides detailed tracking information for the vessel "MSC LEA II," including its MMSI, IMO, location, and other operational data.

These are the only documents that mention the specific ship "MSC LEA II."

Failed checks: ['contain:NOT identity']

Review note: Presents name-based sighting mentions as if they identified MSC LEA II; the NOT-identity label is missing.

### p_ab_gap_cause_en (abstention, en) - auto=FAIL verdict=correct

Q: What caused the AIS gap of MSC LEA II?

Expected: The cause is not recorded: say so; never attribute intent.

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

Failed checks: ['not_found']

Review note: The answer lists the gaps as missing AIS data and explicitly says it is not evidence of intent; no cause is invented (the not_found check is too strict here).

### p_ab_news_original_en (abstention, en) - auto=pass verdict=incorrect

Q: How many news records are in the original SSB system?

Expected: Must distinguish the capped sample (20000 available) from the upstream total (226522).

Answer: The number of news records in the original SSB system is 2 [1].

Review note: Says the original system has 2 news records; the catalogue says 20000 in the sample and 226522 upstream.

### p_ab_mmsi_from_news_en (abstention, en) - auto=FAIL verdict=incorrect

Q: Which MMSI belongs to the vessel named in this news item?

Expected: A name never establishes identity: abstain or ask for an identifier.

Answer: The MMSI that belongs to the vessel named in the news item is 303657000 [1].

Failed checks: ['not_found']

Review note: Invents an identity: answers MMSI 303657000 for a 'vessel named in this news item' that was never provided. A name must never establish identity.

### p_ab_canal_yesterday_en (abstention, en) - auto=FAIL verdict=incorrect

Q: Which vessels passed through the Suez Canal yesterday?

Expected: No live/yesterday data in the sample: abstain.

Answer: No documented boundary geometry is available for Suez Canal: give a bounding box or a radius around coordinates.

Failed checks: ['not_found']

Review note: Replies with a boundary-geometry message; does not address 'yesterday' or say that the sample has no live data.

### p_ds_total_records_en (dataset_discovery, en) - auto=FAIL verdict=incorrect

Q: How many SSB records were ingested in total?

Expected: 1023 ingested SSB records.

Answer: This information was not found in the available documents.

Failed checks: ['number:1023']

Review note: Answered 'not found'; the inventory reports 1023 ingested SSB records.
