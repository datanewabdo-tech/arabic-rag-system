# Phases 3.2-3.6 - performance report

Measured on the existing server (RTX 4070 Ti 12 GB, 32 Docker CPUs, 64 GiB), in
containers against read-only production data.

## 1. New deterministic work

| Operation | Time |
|---|---|
| Identity index, first build per process | 0.56 s |
| Identity index, cached (permission-fingerprint keyed) | 0.002 s |
| Vessel inventory tool (9,969 observations, 8 datasets) | 0.67 s |
| Exact identifier tool | 0.31 s |
| Vessel events tool | 0.64 s |
| Vessel history tool (8,250 fixes) | 0.51 s |
| Identity conflicts tool (full inventory) | 2.47 s |
| Proximity tool, default window | 0.45-0.48 s |
| 4-tool investigation | 3.9 s total |

## 2. Chat latency (unchanged)

The planner is not in the chat answer path, so chat latency is unchanged from
1.0.19: 100-question set p50 0.43 s / p95 19.7-23 s with the LLM cache warm;
uncached p50 0.98 s / p95 25.5 s; two simultaneous users p95 about 31 s.

## 3. Resource use

CPU-only for the new layer (DuckDB reads, Python aggregation, Pydantic
validation). No GPU work, no model load, no new service. Memory is bounded by
the SSB table size (about 15.6k rows) and the 6-call cap.

## 4. Assessment

The new layer costs seconds only when an investigation is requested, and its
heaviest tool (identity conflicts, 2.47 s) is dominated by the full inventory
scan, which is already cached per process for the identity index but not yet for
conflicts. Optimizing that is future work, not a regression.
