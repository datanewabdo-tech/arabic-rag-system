# Phases 3.2-3.6 - data provenance report

## 1. Provenance fields

`app.evidence.model.Provenance` carries: corpus, dataset, document id, source
record id, file name, page, table, row, column, source hash, extraction method,
quality, ingestion time. `ref()` renders a short human-readable source
reference; `EvidenceLedger.summary()` lists every distinct source.

`app.evidence.model.EvidenceItem` adds fact type (OBSERVED / CALCULATED /
INFERRED / HYPOTHESIS), subject, predicate, value, unit, valid time, recorded
time, status and quality. Valid time and recorded time are separate fields, both
UTC.

## 2. Where provenance is filled today

* Planner tools attach dataset/file/record context in their text and coverage
  objects (e.g. `fixes.csv`, `tracked-vessels.csv`, `dataset_catalog.json`).
* The SSB layer's `SsbResult` keeps file/version/document/sheet.
* The document lane keeps `SourceRef` (file, page, chunk ids).

## 3. Gaps

* The evidence ledger is not yet populated by the chat pipeline, so no answer
  has a complete per-claim ledger in production.
* No relational evidence tables exist: provenance lives in memory and in the
  existing `SourceRef`/`SsbResult` fields.
* Extraction-level provenance (bounding boxes, OCR quality) is available in the
  ingestion tables but not yet copied into evidence items.
* No source hash is attached to evidence items yet.

Status: IMPLEMENTED_NOT_FULLY_VERIFIED.
