# Phase 3.1.1 - documentation searchability

## 1. Defect

`_documentation_inventory` inferred searchability from the version status and
the chunk count. It did not check the Qdrant `review_ok` payload, so
"searchable" could be claimed without verification.

## 2. Implementation

`_documentation_inventory(session, roles, lang, verify_points=None)` reports,
per documentation file:

`REGISTERED, INGESTED, HAS CHUNKS <n>, status <status> -> <verdict>`

| Condition | Verdict |
|---|---|
| status not ready or no chunks | `NOT SEARCHABLE (registry: needs_review or no chunks)` |
| eligible, no verifier supplied | `ELIGIBLE ACCORDING TO REGISTRY; SEARCHABILITY NOT VERIFIED` |
| verifier: 0 points | `NOT SEARCHABLE (no points in the vector index)` |
| verifier: all points `review_ok=false` | `NOT SEARCHABLE (x of y points blocked by review_ok)` |
| verifier: some blocked | `PARTIALLY SEARCHABLE (x of y points blocked)` |
| verifier: none blocked | `VERIFIED SEARCHABLE (y points)` |

The source line says whether Qdrant was checked. `verify_points` is supplied
by the pipeline from the existing Qdrant client
(`app/retrieval/search.py::point_counts_for_version`, read-only count on
`version_id` and `review_ok`). Nothing is changed in Qdrant, `needs_review` or
`review_ok`; the caller's document permissions are applied by the registry query
before any point is counted.

## 3. Verified production result

| File | Registry | Qdrant |
|---|---|---|
| DATA_DICTIONARY.md | needs_review, 20 chunks | NOT SEARCHABLE (registry) |
| README.md | needs_review, 12 chunks | NOT SEARCHABLE (registry) |
| reports/README.md | ready, 4 chunks | VERIFIED SEARCHABLE (3 points) |
| schema.sql | ready, 8 chunks | VERIFIED SEARCHABLE (6 points) |

The chunk count is PostgreSQL rows (children + parents); Qdrant holds child
points only, which explains 4 chunks vs 3 points and 8 vs 6.

## 4. Tests

`test_documentation_inventory_distinguishes_registry_from_qdrant`: registered
without verification, verified searchable, partially blocked, fully blocked,
and the human label (`reports/README.md`, not the raw key). Arabic and English
wording are exercised through the live probe and the pattern tests.

## 5. Limitations

Searchability is per document version, not per chunk query. The point counts
come from the alias collection; no other collection is scanned.
