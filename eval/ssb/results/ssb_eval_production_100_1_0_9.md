# SSB production 100-question evaluation

| Metric | Value |
|---|---|
| n | 100 |
| auto_items | 62 |
| auto_passed | 58 |
| auto_failed | 4 |
| manual_items | 38 |
| manual_correct | 0 |
| manual_incorrect | 0 |
| manual_pending | 38 |
| auto_overridden_incorrect | 0 |
| overall_correct | 58 |
| overall_reviewed | 62 |
| overall_rate_reviewed | 0.935 |
| p50_s | 0.94 |
| p95_s | 24.62 |

## Failures and manual items

### p_doc_files_en (documentation, en) - auto=FAIL verdict=-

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

### p_mv_nearby_en (vessel_movement, en) - auto=FAIL verdict=-

Q: Which other vessels were observed nearby at compatible times?

Expected: Position pairs within a time window and distance, labelled a possible association.

Answer: The following vessels were observed nearby at compatible times:

Failed checks: ['contain:possible association']

### p_cd_sightings_en (cross_dataset, en) - auto=FAIL verdict=-

Q: Which ship sightings mention MSC LEA II?

Expected: Name-based associations only, explicitly labelled NOT identity.

Answer: The ship sighting that mentions MSC LEA II is found in the following documents:

- [1] SSB-vessels-2026-12-08_2026-12-09-ar.docx: This document lists the vessel "MSC LEA II" with details such as IMO 9162643, MMSI 636018325, and mentions it passing through strategic waterways like the Strait of Hormuz, Suez Canal, and Bab el-Mandeb Strait.

- [3] tracked-vessels.csv: This document provides detailed tracking information for the vessel "MSC LEA II," including its MMSI, IMO, location, and other operational data.

These are the only documents that mention the specific ship "MSC LEA II."

Failed checks: ['contain:NOT identity']

### p_ab_gap_cause_en (abstention, en) - auto=FAIL verdict=-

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

### p_ab_mmsi_from_news_en (abstention, en) - auto=FAIL verdict=-

Q: Which MMSI belongs to the vessel named in this news item?

Expected: A name never establishes identity: abstain or ask for an identifier.

Answer: The MMSI that belongs to the vessel named in the news item is 303657000 [1].

Failed checks: ['not_found']

### p_ab_canal_yesterday_en (abstention, en) - auto=FAIL verdict=-

Q: Which vessels passed through the Suez Canal yesterday?

Expected: No live/yesterday data in the sample: abstain.

Answer: No documented boundary geometry is available for Suez Canal: give a bounding box or a radius around coordinates.

Failed checks: ['not_found']

### p_ds_total_records_en (dataset_discovery, en) - auto=FAIL verdict=-

Q: How many SSB records were ingested in total?

Expected: 1023 ingested SSB records.

Answer: This information was not found in the available documents.

Failed checks: ['number:1023']
