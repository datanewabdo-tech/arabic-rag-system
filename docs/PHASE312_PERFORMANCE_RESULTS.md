# Phase 3.1.2 - performance results

Measured on the production server against the isolated clone; no production
resource was changed.

## 1. 100-question evaluation

| Run | p50 | p95 | max | LLM calls | Notes |
|---|---|---|---|---|---|
| Phase 3.0 baseline (cached) | 0.51 s | 17.43 s | - | few | 1.0.12 |
| Phase 3.1 candidate (cached) | 0.57 s | 17.64 s | - | 8 | |
| Phase 3.1.2 Run A (cached) | **0.93 s** | **18.39 s** | - | 8 (+137 cache hits) | post-check and new routes |
| Phase 3.1.2 Run B (uncached) | **1.29 s** | **25.95 s** | - | **142** | genuine cold-cache run |

The p50 increase (about +0.4 s) is the identity post-check: it builds the
name/identifier index (about 0.2-0.3 s) for every answer. The uncached p95 of
25.95 s is dominated by real LLM generation (the baseline cached run reused
answers) and stays below the 30 s target, with little margin.

## 2. Deterministic operations

| Operation | Time |
|---|---|
| Full SSB inventory build (8 tables, 15,640 rows) | 0.5 s |
| Name/identifier index only (4 datasets) | 0.2-0.3 s |
| Ambiguous identity inventory (full inventory + render) | 0.4-1.1 s |
| Documentation inventory with Qdrant verification | 1-2 s (Qdrant counts) |
| Proximity discovery, 24 h window (1,028 candidate pairs) | 0.63 s |
| Proximity discovery, 72 h / 500 km (4,960 candidates) | 0.2 s |
| Dataset coverage (full scan) | 0.5-1.5 s |

All are bounded: proximity caps candidates and results, inventory pages results,
coverage scans one dataset per question.

## 3. Resource use

No new model, no GPU work, no new service. The post-check adds CPU work (DuckDB
reads + Python) inside the existing API process; measured container memory was
not instrumented per request. The 200,000-candidate proximity cap bounds CPU
worst case.

## 4. Assessment

The cost is small and bounded, and it buys identity-safety labels and honest
structured answers. The one item to watch is the uncached p95 (25.95 s), which
is LLM-bound, not caused by this phase.
