# Phases 3.2-3.6 - migration report

## Result

**No migration was created or executed.** Database revision remains
`5d2c9a7b41e0`.

## Why

Phase 3.3 asks for a relational evidence model, but the evidence ledger is
implemented in memory (as Phase 3.4 explicitly allows) and no existing table was
found that must change for the implemented scope. Creating evidence tables is
still open work; it will be an additive migration tested on an isolated clone,
never on production.

## Existing schema facts used

* `documents`, `document_versions`, `chunks`, `units`, `tables`,
  `document_roles`, `roles`, `permissions`, `role_permissions`, `messages`,
  `llm_cache` - inspected, unchanged.
* Structured SSB data lives in per-version DuckDB files referenced by `tables`.

## Compatibility

* The deployed 1.0.19 schema is compatible with all code on this branch: no
  model or query changed.
* The candidate image starts against the existing database revision.
* Rollback: none needed (no schema change).

## Planned migration (not implemented)

An additive set of evidence tables (`evidence_entity`, `evidence_identifier`,
`evidence_observation`, `evidence_relationship`, `evidence_claim`) with
`valid_from/valid_to/recorded_at`, foreign keys to existing documents and
structured records, and no changes to existing columns. It must be tested with
upgrade + downgrade on a clone before any production consideration.
