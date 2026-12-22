# SSB RAG Evaluation Question Bank

Generated from the uploaded `SSB-RAG-Sample(2).rar` archive.

## Contents

- Total QA records: **4,911**
- English questions: **2,457**
- Arabic questions: **2,454**
- Every record contains a question, expected answer, language, category, source evidence, expected values, answerability, and notes.
- JSONL is recommended for automated evaluation; CSV is convenient for spreadsheet review.

## Evaluation integrity

1. Answers were derived from supplied source files, not from the RAG application's own responses.
2. AIS fix counts, date ranges, daily totals, per-vessel gaps, and track-path estimates were calculated from `vessels/fixes.csv`.
3. Track-path distance is the sum of straight-line haversine distances between consecutive stored fixes in UTC order. It is not a reconstructed navigational route and does not interpolate missing intervals.
4. Relative seven-day questions are anchored to the latest timestamp in the dataset, not the machine's current date.
5. Manifest full-source counts are distinguished from records in the supplied sample. The archive documentation warns that samples are not exhaustive.
6. Report facts are sourced from the named DOCX reports. The wording of a report is not treated as an independent risk assessment.
7. Missing source fields are identified as not recorded; values are not invented.
8. Record-level questions are included for vessel events, area contacts, military AIS contacts, and ship sightings. Repeated sightings are disambiguated by source record ID.
9. Repeated paraphrases sharing the same expected values should be grouped when reporting intent-level accuracy; they are not independent facts.

## Category counts

- `ais_daily_counts`: 72\n- `ais_dataset_overview`: 6\n- `ais_rankings`: 4\n- `ais_relative_window`: 2\n- `ais_track_distance`: 44\n- `ais_vessel_comparison`: 2\n- `ais_vessel_metrics`: 792\n- `ais_vessels_by_day`: 36\n- `area_contact_record`: 1,516\n- `area_sweep_availability`: 6\n- `collection_counts`: 6\n- `document_report_facts`: 55\n- `manifest_full_source_counts`: 28\n- `manifest_sample_counts`: 62\n- `military_ais_contact_record`: 76\n- `screening_state`: 8\n- `ship_sighting_record`: 924\n- `tracked_vessel_identity`: 384\n- `tracked_vessel_overview`: 6\n- `vessel_event_counts`: 32\n- `vessel_event_record`: 752\n- `vessel_event_severity`: 6\n- `vessel_events_by_vessel`: 92\n
## Recommended use

- Score Arabic and English separately using `language`.
- Compare `expected_values` for value-level checks, not only semantic similarity.
- Use `source_evidence` to trace answers to the supplied sample.
- Use this as a development/validation bank. Create a separate fresh sealed set before candidate acceptance; do not tune against sealed expected answers.
