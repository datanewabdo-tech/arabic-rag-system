# SSB sample - assessment (Phase 1)

Read-only inspection of the actual sample directory
`D:\Rag project\CHINA\SSB-RAG-Sample` (WSL: `/mnt/d/Rag project/CHINA/SSB-RAG-Sample`)
on 2026-12-16, against the existing RAG codebase
(`D:\arabic-rag-system`, branch `fix/phased-final-readiness`).
Nothing was written to the sample, to the RAG database or to Qdrant.
The RAR archive was **not** used: the directory is the runtime source.

## 1. Verified inventory

Every JSONL/CSV/GeoJSON file was counted programmatically
(`eval/ssb/sample_inventory.py`); the documentation was read
(`README.md`, `DATA_DICTIONARY.md`, `manifest.json`, `schema.sql`, `reports/README.md`).

| Path | Format | Records | Role |
|---|---|---|---|
| `documents.jsonl` | JSONL envelope | **66,300** | **canonical** combined record source |
| `observations/*.jsonl` (14 kinds) | JSONL envelope | 20,000 news, 10,000 gps, 10,000 flight, 3,000 taranis, 3,000 telegram, 2,000 market, 2,000 drone, 2,000 conflict, 2,000 thermal, 2,000 strike, 1,500 ship, 1,000 gps-event, 237 maritime, 15 alert | exact copies of `documents.jsonl` records |
| `documents.jsonl` map events | JSONL envelope | 5,671 | copied by `maps/map-events.jsonl` |
| `vessels/*.jsonl` | JSONL envelope | 24 tracked vessels, 758 area contacts, 376 events, 22 tracks, 61 screening states, 75 sweeps | exact copies of `documents.jsonl` records |
| `naval/*.jsonl` | JSONL envelope | 462 ship sightings, 38 AIS contacts, 44 place cache | exact copies |
| `vessels/fixes.csv` | CSV | **8,250 AIS fixes**, 22 vessels | **not** in `documents.jsonl`: canonical AIS source |
| `locations.csv` | CSV | 33,170 | derived convenience export (see §5) |
| `maps/*.geojson` | GeoJSON | 26,741 points, 5,671 map events, 22 track LineStrings, 758 contacts | derived representations |
| `manifest.json` | JSON | file counts + full per-kind source counts | documentation |
| `schema.sql` | SQL | source-store table definitions | documentation |
| `reports/` | DOCX (11), PDF (1), TXT (2) | see §6 | narrative reports, Arabic and English |

**Duplicate analysis (verified by record identity, not filename):** every
category JSONL record was compared field-by-field (`id`, `text`, `metadata`)
with `documents.jsonl`: **100 % identical, 0 differ, 0 missing** in all 25
files. `documents.jsonl` is therefore the canonical record source and the
category files add nothing. `fixes.csv`, `locations.csv`, the GeoJSON files and
the reports are the only non-duplicated content.

**Language of the 66,300 records** (script majority of `text`): 61,486
English, 4,703 Arabic, 111 mixed/no letters. Arabic records are the Telegram,
Taranis, maritime-alert, vessel-event and part of the news material.

**Geolocation:** 33,829 records carry a numeric latitude/longitude in their
metadata (mostly gps, flight, drone, thermal, map events, contacts).

## 2. Documentation findings

* `README.md` - sample generated 2026-12-15 from the local SSB stores, opened
  read-only; deterministic sampling spread over the whole time range, not the
  newest rows; caps per kind (e.g. news 20,000 of 226,522 stored); `--scale`
  can produce more or less. `users.sqlite`, `alert-bot.sqlite`,
  `vessel-telegram.json` and `.env` were excluded on purpose.
* `DATA_DICTIONARY.md` - envelope `{id, text, metadata}`; `id` is stable and
  prefixed by collection (`obs:`, `vessel:`, `vessel_event:`, `map_event:`...).
  Collection fields are documented per dataset (see §3).
* `manifest.json` - `scale=1`, `totals.documents=66,300`, per-file counts,
  `observations.fullCountsByKind` (the **original store totals**, e.g. news
  226,522), `sampledCaps`, and `sourceInventory` (rows per upstream source).
  Original totals and sample counts are different numbers and must never be
  confused.
* `schema.sql` - the source SQLite schemas (observations, vessels, map events,
  ship intel, AIS contacts, place cache, ship positions, KML sources).
* `reports/README.md` - the DOCX reports are real generated outputs; the TXT
  files are the weekly assessment text exports; the PDF is the rendered
  screening guide.
* Honesty notes from the README: a sanctions match is a **lead**, not a
  designation; AIS gaps are never proof of intent; GPS interference cells are
  reported observations, not attribution.

## 3. Categories, meaning and classification

`documents.jsonl` has 6,300 records with `collection=observations` and 14 kinds,
plus vessel, naval and map collections. Classification used for the RAG design
(details and final decisions in `SSB_INGESTION_DESIGN.md`):

**Narrative / document content** - news (20,000), telegram (3,000),
taranis (3,000), strike (2,000), conflict (2,000), maritime (237),
alert (15), vessel events (376), ship sightings (462), map events (5,671
curated/auto events with title/description), tracked-vessel descriptions (24),
screening states (61), all DOCX/PDF/TXT reports, and the documentation files.

**Structured / point data** - gps (10,000), flight (10,000), drone (2,000),
thermal (2,000), ship (1,500), gps-event (1,000), market (2,000), area contacts
(758), AIS contacts (38), place cache (44), area sweeps (75), tracks (22),
`fixes.csv` (8,250 AIS fixes), GeoJSON geometries.

**Operational metadata, not user-facing retrieval** - `source_runs.jsonl`
(17 collection-job health rows). Kept in the system but not offered as
knowledge to ordinary questions.

## 4. Timestamp semantics

| Field | Meaning | Example |
|---|---|---|
| `occurred_at` | when the event reportedly occurred (can be a date-only value for GPS cells) | 2006-12-15 for a news item recorded 2026-12-07 |
| `recorded_at` | when the SSB application/source recorded it | 2026-12-07 |
| AIS fix `at` | when the position was reported | 2026-11-10 to 2026-12-15 |
| vessel event `occurred_at` / `created_at` | event time vs. system creation | both present |
| ship sighting `posted_at` / `collected_at` / `seen_at` | source post vs. collection vs. sighting date | `date_source=x` marks estimated dates |

The sample really contains records whose occurrence is historical and whose
recording is 2026 (e.g. a 2006 news item recorded 2026-12-07). A query must use
the field the user asks about and never silently substitute one for the other.

## 5. Vessel and geographic coverage

* **AIS fixes** (`fixes.csv`): 8,250 rows, 22 vessels (22 MMSI), from
  2026-11-10T23:01 to 2026-12-15T06:54. **November: 4 fixes only; December:
  8,246.** Coverage is very uneven: 4,869 fixes for the busiest hull, 1 fix for
  several others; 7,914 rows carry SOG. A "movement history in November" is
  therefore mostly *not supported* by this sample and must be answered with the
  actual coverage, not a fabricated track.
* Vessel identity: `tracked-vessels.jsonl` has name, IMO, MMSI, flag, type;
  `fixes.csv` has `vessel_key` (`mmsi:...`) and MMSI. Joins must use MMSI/IMO/
  vessel_key.
* Egypt area contacts: 758 contacts (`inside_eez`, `dest_is_egypt`,
  destination port). Tracks: 22 downsampled LineStrings.
* **`locations.csv` is not authoritative.** It has 33,170 rows with raw ids that
  do not match the `documents.jsonl` id form for map events, it omits 462 ship
  sightings, 95 vessel events, 38 AIS contacts and 22 tracked vessels, and it
  disagrees with the metadata directly. Geographic coverage must be computed
  from each record's own `metadata.lat/lon`.
* No boundary geometry for named seas is shipped. "Red Sea", "Gulf of Suez",
  "Suez Canal", "Bab el-Mandeb" can only be answered with a user-supplied
  bounding box/radius or a documented geometry added later - never an invented
  polygon.

## 6. Reports

| File | Lang | Notes |
|---|---|---|
| `SSB-maritime-2026-11-20_2026-11-30-ar.docx` | AR | maritime/UKMTO |
| `SSB-maritime-2026-08-01_2026-10-31-en.docx` | EN | maritime |
| `SSB-maritime-weekly-2026-11-17_2026-11-23-{en,ar}.docx` | EN/AR | 55 paragraphs, 5 tables, 3 images each |
| `SSB-maritime-weekly-2026-11-17_2026-11-23-{en,ar}.txt` | EN/AR | text export of the same weekly report |
| `SSB-vessel-screening-2026-12-11_2026-12-12-{en,ar}.docx` | EN/AR | screening |
| `SSB-vessels-2026-12-08_2026-12-09-{en,ar}.docx` | EN/AR | vessel watch |
| `SSB-sitrep-houthi-saudi-2026-11-20_2026-11-30-en.docx` | EN | situation report |
| `SSB-aircraft-2026-10-01_2026-10-07-en.docx` | EN | aircraft tracks |
| `SSB-screening-guide-ar-en.docx` / `.pdf` | AR/EN | the same operator guide |

Duplicate decisions (verified): the weekly TXT exports contain the **same
vocabulary as their DOCX** (EN 350/350 shared words, AR 579 of 585/583) and are
a flattened rendering, so the DOCX is canonical and the TXT is kept as a
documented duplicate (not ingested twice). The screening guide PDF is the same
document as the DOCX (same title, content), so the DOCX is canonical. EN/AR
pairs are translations, not duplicates - both are kept.

## 7. Parsing limitations

* `documents.jsonl` is 66,300 records in one 65 MB file: ingesting it as one
  text document would destroy record identity. It must be split by record.
* The category JSONL files repeat `documents.jsonl`; ingesting both would
  double every record.
* `locations.csv` id conventions and coverage are inconsistent (§5).
* GeoJSON files are derived from the JSONL records (except geometry detail);
  they must not become independent copies of the same facts.
* DOCX reports embed tables and images; plain paragraph extraction would lose
  them. The existing DOCX parser handles tables and image extraction.
* Arabic is stored exactly as received in UTF-8; shell arguments must not be
  used to pass it (files/scripts only).

## 8. Risks and proposed solutions

| Risk | Proposed solution |
|---|---|
| 66,300 SSB records flood retrieval and crowd out IMF/other sources | corpus tag `corpus=ssb` in the payload + corpus-aware candidate allocation in the retriever (design §6) |
| One document per record = 66,300 documents and storage files | ingest through the existing pipeline in batches; pilot 1,000; enrichment disabled for very short records |
| LLM guessing vessel statistics | deterministic SSB structured functions over DuckDB tables; the LLM only extracts parameters and explains results |
| AIS sample too sparse in November | the movement function reports fix count, first/last, gaps and refuses a route when data is insufficient |
| Name-only vessel matches | resolve by MMSI/IMO/vessel_key first; ambiguous names ask for clarification |
| Duplicate ingestion | `document_key = ssb:<stable id>` + SHA-256 duplicate detection of the existing registry |
| `occurred_at` vs `recorded_at` confusion | both preserved in metadata; the query layer picks by the question's wording |
| Sample counts presented as source totals | manifest originals vs sample counts stored in metadata and stated in answers |

## 9. Existing RAG capabilities found

The current application already provides: file ingestion with SHA-256
deduplication and versioning (`services/documents.py`), parsing for
TXT/MD/JSON/CSV/DOCX/PDF/XLSX/GeoJSON-via-JSON, chunking, BGE-M3 dense +
BM25 sparse hybrid retrieval with RRF and BGE reranking, parent/child sections,
permission filtering inside Qdrant, DuckDB tables with text-to-SQL
(`table_calc`), completeness and number verification, Arabic/English handling,
and the evaluation harness. The SSB integration will reuse these and add only:
a corpus tag and corpus-aware retrieval, an SSB ingestion driver, deterministic
SSB structured functions, and SSB evaluation assets.
