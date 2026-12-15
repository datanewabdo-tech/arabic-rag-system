# Phase D - starting state (2026-12-15)

Recorded before any Phase D code change.

## Repository

| Item | Value |
|---|---|
| Working branch at start | `fix/phasec-readiness-corrections` |
| Phase C code commit | `de0142f` ("Phase C: warning/answer boundary, table relevance, review_ok lifecycle, designation check") |
| Previous candidate commit | `fd519ec72ad59b9e7e1f2aa12e05ae4aba6c2ab5` |
| Phase D branch | `fix/phased-final-readiness` (from `de0142f`) |
| Production image | `rag-backend:1.0.6` (ID `ec29cf198518`) - untouched |
| Other preserved images | `rag-backend:1.0.5`, `1.0.4`, `1.0.3`, `1.0.2`, `1.0.1` |

The working tree carried the Phase B/C evaluation files and the pre-existing
`tmp_set_image.py` modification; nothing was reset, cleaned or discarded.

## Sealed evaluation file

`eval/phaseb/sealed_v2.jsonl`
SHA-256 `6575DA51AAEE9FAB4440B75DE88A07CA19EC1D68A59C50E57D59275B96C25CD7`
Verified before Phase D testing (and re-verified after the final run).

## Phase C results this phase starts from

| Set | 1.0.6 | Phase C final |
|---|---|---|
| Abstention (12) | 9/12 | 11/12 (A07 failed) |
| Completeness (13) | 10/13 | 11/13 (C09, C13 failed) |
| Live regression set (24) | 20/24 | 21/24 |
| Sealed set (6) | 4/6 | 4/6 (S2 page artefact, S6 wrong resolution) |

Results are preserved in `eval/phaseb/results/`; the Phase C report is
`docs/PHASE_C_READINESS_2026-12-15.md`.

## Services (read-only use)

The production-like stack was running: `rag-prod-api-1`, `rag-prod-worker-1`,
`rag-prod-vllm-1` (Qwen3-8B-AWQ), `rag-prod-qdrant-1`, `rag-prod-postgres-1`,
`rag-prod-redis-1`. No service, volume, configuration or stored data was changed.
