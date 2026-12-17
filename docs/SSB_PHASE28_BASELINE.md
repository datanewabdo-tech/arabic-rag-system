# SSB Phase 2.8 - baseline (recorded before any change)

Date: 2026-12-17. Everything below was read from the live environment; nothing
was modified.

## Source and images

| Item | Value |
|---|---|
| Branch / commit | `fix/phased-final-readiness` / `ac93599ed751cd0da3bd68707dd7968d1209ff6d` |
| Working tree | clean except the pre-existing `tmp_set_image.py` modification and untracked evaluation/scratch artefacts (preserved) |
| Deployed backend | `rag-backend:1.0.12`, `sha256:dcd7a733c9be0bae38351a1649074ee785370c79607f8e0c91eea88f1eaa6fa8` |
| Earlier images preserved | 1.0.11 `3f197b8bf968`, 1.0.10 `5056b62de469`, 1.0.9 `0e41aa085b6a`, 1.0.8 `d8f9a3a2affa`, 1.0.7 `394d560cd810` |
| Frontend | `rag-frontend:1.0.0` |
| Running services | api, worker, frontend, vllm, qdrant, postgres, redis - all healthy |

## Data stores

| Item | Value |
|---|---|
| DB revision | `5d2c9a7b41e0` |
| documents / versions / chunks | 1037 / 1038 / 12081 |
| SSB documents / versions / chunks | 1023 / 1023 / 10639 (2641 parent + 7998 child) |
| units / tables / users / roles | 1542 / 194 / 4 / 6 |
| Qdrant | collection `chunks_bge-m3_v1`, alias `chunks`, 8913 points (7998 of SSB documents) |

## Current SSB inventory behaviour (deterministic layer, no LLM)

21 inventory-style questions (12 English, 9 Arabic from the mission list) were
passed to `app.ssb.query.compute` as `chat_user`:

* **5 have a deterministic handler**: "how many unique vessels" (answered from
  fixes only: 22 vessels / 22 MMSI / 23 IMO), "which datasets contain ..."
  (dataset-level inventory), "how many records were examined" (dataset-level
  inventory), "which vessel records appear in multiple datasets" (dataset-level
  inventory), "show source records for MSC LEA II" (AIS movement history).
* **16 have none** and fall through to semantic retrieval + the LLM: all vessel
  names, all MMSI, all IMO, records containing an MMSI, confirmed identifiers,
  name-only mentions, identifier conflicts, identity evidence.

The dataset inventory itself works: 55 catalogue entries for `chat_user` and
`admin`, 53 for `ssb`.

## Existing evaluation baseline

| Set | Result |
|---|---|
| Public SSB set (25) | 25/25 |
| Production 100-question set | 79/100 (62 automated: 58 pass; 38 human-reviewed: 20 correct / 18 incorrect), p50 0.59 s, p95 17.11 s |
| Backend suite | 411 passed, 52 skipped (Postgres/Qdrant integration tests in the test container) |
| NSPO regression | 62 companies, cited page 100 |

## Backup and rollback

* Latest full backup: `D:\backups\deploy-1.0.11-20261217-122902` (PostgreSQL
  dump, Qdrant snapshot, storage archive, `.env`, TLS, SHA256SUMS).
* Rollback for the deployed release: `docs/SSB_PHASE27_DEPLOYMENT_REPORT.md`
  (`RAG_BACKEND_IMAGE=rag-backend:1.0.10`, recreate api/worker, restart
  frontend; no data step).
* Baseline data restore: `scripts/restore.sh <backup folder>` (see
  `docs/SSB_PRODUCTION_ROLLBACK.md`).

## Known limitations carried into Phase 2.8

1. Vessel-name/MMSI/IMO inventory questions have no deterministic handler.
2. "Unique vessels" counts only fixes (22) plus 23 IMO from tracked-vessels.
3. Name-only mentions are not distinguished from identities; 431 distinct
   names map to more than one identifier set.
4. The inventory is dataset-level, never per-vessel.
5. Catalogue counts are sample counts; upstream totals are known for only some
   entries and must never be substituted.
6. Catalogue entries share physical tables (e.g. `ship_sightings/discovered`
   and `ship_sightings/fleet` are one 462-row table; `vessel_events/*` one
   376-row table), so summing catalogue counts would double count.
7. Provenance exists per deterministic answer (`SsbResult.source_*`) but not
   per vessel or identifier.
