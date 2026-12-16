# SSB sample - ingestion and retrieval design (Phase 1)

Companion to `SSB_SAMPLE_ASSESSMENT.md`. It describes the integration into the
**existing** RAG application (shared knowledge base), the smallest changes
needed, and the rollback. Pilot scope is marked; anything not marked is for the
full phase or later.

## 1. Architecture

```
SSB sample directory (D:\Rag project\CHINA\SSB-RAG-Sample)
        |
        |  app/ssb/sample.py        read-only readers, stable ids, metadata mapping
        v
app/ssb/ingest.py  --->  existing document registry (services/documents.py)
        |                 document_key = ssb:<stable id>
        |                 file_metadata.ssb = {...provenance...}
        v
existing ingestion pipeline (parse -> quality -> tables -> chunk -> embed -> finalize)
        |                 (enrichment disabled for SSB short records)
        v
PostgreSQL (documents, versions, units, chunks, tables)  +  Qdrant (corpus=ssb)
        |
        +--> corpus-aware hybrid retrieval (unchanged BGE-M3/BM25/RRF/reranker)
        |
        +--> app/ssb/structured.py + query.py: deterministic vessel/AIS/geo functions
             over the DuckDB tables, LLM only extracts parameters and explains
```

No new service, database or vector store. The existing `worker`/`api` images
carry the code; no live SSB system is contacted.

## 2. Ingestion mapping

| SSB content | Canonical source | Representation in RAG |
|---|---|---|
| Narrative observations (news, telegram, taranis, strike, conflict, maritime, alert), vessel events, ship sightings, map events, tracked-vessel/screening descriptions | `documents.jsonl` (already deduplicated) | one RAG document per record, Markdown text, `corpus=ssb` |
| Documentation (README, data dictionary, manifest summary, schema, reports README) | the files | one RAG document per file (text/markdown), `corpus=ssb` |
| Reports (DOCX/PDF) | `reports/` (DOCX canonical; TXT exports and the guide PDF are documented duplicates) | normal file ingestion (DOCX parser keeps tables/images) |
| AIS fixes | `vessels/fixes.csv` | CSV document -> DuckDB table `fixes` (+ row text chunks) |
| Tracked vessels, vessel events, screening state, AIS contacts, area contacts, ship sightings, map events | `documents.jsonl` metadata, exported as CSV | CSV documents -> DuckDB tables for deterministic queries |
| `source_runs.jsonl` | `documents.jsonl` | stored but tagged `source_category=source_run`, not offered as knowledge |
| GeoJSON / locations.csv | derived | not re-ingested; geometry comes from record metadata / tables |

Every record is stored once. The category JSONL copies are never ingested.

## 3. Metadata schema

Preserved on `DocumentVersion.file_metadata["ssb"]` (JSONB, no migration) and in
the record text header:

```
ssb: {
  "id": "obs:news:...", "collection": "observations", "kind": "news",
  "source": "Gulf News", "occurred_at": "...", "recorded_at": "...",
  "lat": 12.3, "lon": 45.6, "theater": "houthi-saudi", "url": "...",
  "vessel_key": "mmsi:...", "mmsi": "...", "imo": "...",
  "sample_file": "documents.jsonl", "sample_scale": 1
}
corpus: "ssb"
```

* `documents.document_key` = `ssb:<record id>` (e.g. `ssb:obs:news:657d...`),
  `ssb:report:<file>`, `ssb:doc:<file>`, `ssb:table:<name>`.
* `documents.title` = short human label (kind, source, date).
* `document_versions.file_name` = sanitised stable id + extension, so a
  citation is traceable back to the SSB record.
* Original text is stored unchanged; nothing is translated or rewritten.

## 4. Identity and idempotency

* External identity = the SSB stable record id; it maps to
  `document_key = ssb:<id>`. Filenames are never identity.
* Re-running the ingestion: unchanged records have the same SHA-256 ->
  `register_file` reports DUPLICATE and nothing is re-indexed.
* Changed records (same key, new hash) become a new version of the same
  document; the old version is demoted only when the new one finishes, using
  the existing versioning (`promote_to_latest`).
* Absent records are never deleted: the driver only adds/updates what exists in
  the sample.
* Tables are rebuilt from their canonical CSV with the same document key.

## 5. Permissions and shared knowledge base

SSB documents are ordinary shared documents with the existing default
visibility (`DEFAULT_DOCUMENT_ROLES`, i.e. the same shared roles as other
sources). `corpus=ssb` is a source tag, not a permission: the Qdrant permission
filter still applies, so a `chat_user` cannot see a document restricted to
`super_admin`. The pilot verifies access as the real `chat_user` role and as a
role-less user.

## 6. Corpus-aware retrieval

* `corpus` is added to the Qdrant payload (`"ssb"` or `"main"`), derived from
  the document key prefix. Existing points without the field count as `main`
  (same rollout pattern as `review_ok`).
* `permission_filter(..., corpus=...)` adds the corpus condition *inside* the
  existing filter, never as a post-filter.
* `Retriever.search` accepts a corpus hint:
  * clear hint -> one filtered query (existing behaviour, plus a filter);
  * no hint -> one query per corpus, candidates merged alternately (fair
    allocation) and then reranked together, so a large SSB corpus can never
    crowd out IMF/other sources and vice versa.
* Hints are conservative rules in the pipeline (SSB-specific terms ->
  `ssb`; IMF/Egypt/finance terms -> `main`; anything ambiguous, including
  "Houthi"/"TARANIS" which exist in both corpora -> no hint).
* Thresholds, reranker and fusion are unchanged.

## 7. Structured query layer

* Structured SSB datasets are DuckDB tables registered by the existing tables
  stage (one file per version, attached read-only by `table_sql.run_sql`).
* `app/ssb/structured.py` holds deterministic functions over AIS fix rows:
  first/last position, position nearest a time, fix count in range,
  chronological history, track, geodesic distance travelled (fix count and
  method stated), SOG statistics (observation count), gaps (explicit
  threshold, last fix before, first after, duration, no cause inferred),
  revisited locations, visited locations, vessel-vessel proximity at
  compatible times, activity per day.
* `app/ssb/query.py` parses the question deterministically (MMSI \d{9}, IMO
  \d{7}, vessel name, month/date range, function keywords), resolves the
  vessel by MMSI/IMO/vessel_key then name (ambiguous -> ask), runs the
  function, and formats an answer with coverage (fix count, first/last
  timestamp, sample caveat) and a `[n]` citation to the fixes/table record.
* The pipeline intercepts these questions before free-form SQL: the LLM may
  still route/extract, but every number comes from the function. A question
  the layer cannot resolve falls back to the existing `table_calc`/`fact`
  behaviour.
* Named geographic areas without shipped geometry are answered only for an
  explicit radius or bounding box; otherwise the answer says the boundary is
  not documented.

## 8. Citation design

Every SSB answer cites numbered sources exactly like today:
`[n] file_name - page/sheet` (or the table's page). For records the file name
is the SSB id-based name, so the citation resolves to the SSB record; the
record text starts with `SSB id: <id>` and the provenance fields. Structured
answers cite the fixes/table source and name the vessel identifiers used.

## 9. Rollback

Only SSB records are removable, through the application's existing document
deletion (soft delete + purge, or `python -m app.cli` document deletion):

1. Identify: `SELECT id FROM documents WHERE document_key LIKE 'ssb:%'`.
2. Trash/delete those documents with the application's document service
   (`DOCUMENT_DELETE_MODE=trash` by default; purge after retention), which
   removes their Qdrant points by version.
3. Verify: documents with `document_key LIKE 'ssb:%'` = 0; Qdrant points of
   those versions = 0; all non-SSB counts equal the pre-ingestion snapshot.
4. Never delete a collection, a volume or non-SSB rows.

Pre-ingestion backups are mandatory and verified before any persistent write
(`/mnt/d/backups/`).

## 10. Implemented in the pilot

| Piece | Status |
|---|---|
| Corpus tag (`app/core/corpus.py`), Qdrant payload `corpus`, permission filter, per-corpus candidate allocation | implemented, tested |
| `app/ssb/sample.py` - canonical readers, record mapping, stratified sampling, CSV export | implemented, tested |
| `app/ssb/ingest.py` + `app.cli ingest-ssb` - register/run through the production pipeline, resumable, idempotent, `--refresh-metadata`, `--authorized-full` gate | implemented, exercised on the pilot |
| `app/ssb/structured.py` - first/last/nearest position, range, count, history, distance (haversine, fix count, sparse label), SOG stats, gaps, time span, visits/revisits, proximity, daily activity, bbox/radius/nearest-point/grid counts, event counts, vessel resolution | implemented, unit-tested |
| `app/ssb/query.py` - deterministic intent and parameter parsing, vessel and period resolution, bilingual formatting, event counting; wired into the table route before free SQL | implemented; movement/count/gaps/visits/activity/events exercised live |
| `ParseStage` metadata merge (provenance survives parsing) | implemented, tested |
| `eval/ssb/` - inventory script, question catalogue, sealed 25 %, runner | implemented |
| Geographic/bbox and proximity *question intents* | functions implemented and tested; wiring into the question layer deferred |
| Cross-dataset narrative/structured joins | deferred to the full phase |
| Full 66,300-record ingestion | gated on `GO FULL` |

## 11. Test strategy

* Unit: sample readers, id mapping, record -> document mapping, table CSV
  export, every structured function on synthetic fix sets (including sparse
  data, gaps, ambiguous vessel), permission/corpus filter construction.
* Integration (isolated fixtures): ingestion idempotency (same input twice ->
  no duplicate), changed record -> new version, rollback query, corpus-aware
  merge ordering.
* Live pilot: the actual pipeline on the production stack, `corpus=ssb`,
  measured counts and metadata.
* Regression: the existing 24-question set + abstention/completeness sets
  before/after the pilot; one- and two-user responsiveness.
* SSB evaluation: `eval/ssb/` question catalogue (Arabic/English, all required
  categories), sealed 25 % subset, expected values computed from the source
  data with DuckDB/Python, run as `chat_user` through the real pipeline.
