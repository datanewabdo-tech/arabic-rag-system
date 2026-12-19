# Phases 3.7-3.10 - baseline audit (G0)

Date: 2026-12-19. Read-only. No production resource was modified.

## 1. Repository state

| Item | Value |
|---|---|
| Branch | `phase32-evidence-first-intelligence` |
| HEAD | `cfa35c9861475c98ab8bf5bf4c793184194dd70b` |
| Working tree | pre-existing user change `tmp_set_image.py` + untracked docs/scratch (preserved, not staged) |
| Backend suite at this commit | 564 passed, 57 skipped (last run on this branch) |

## 2. Production checkpoint (read-only)

| Item | Value |
|---|---|
| Backend | `rag-backend:1.0.19` = `sha256:4007a1d9e6bb85ed78c1604505ffb0c6f931e2b8bac4987d24ec46a626959054` |
| Containers | api (healthy), worker, frontend (healthy), vllm/qdrant/postgres/redis healthy |
| `/api/health` | 200 |
| DB revision | `5d2c9a7b41e0` |
| Documents / versions / chunks / tables | 1,037 / 1,038 / 12,081 / 194 |
| Qdrant | `chunks_bge-m3_v1` (alias `chunks`), 8,913 points |
| Disk free (D:) | about 465 GB |
| Last full backup | `D:\backups\deploy-1.0.19-20261219-170914` (verified in the deployment record) |

## 3. Evaluation suites found and hashed (SHA-256 prefix)

| File | Hash prefix |
|---|---|
| `eval/ssb/questions.jsonl` (25) | 378A310B9C0964D2 |
| `eval/ssb/production_100_questions.jsonl` | CA1B9ABD11415E29 |
| `eval/ssb/inventory_questions.jsonl` (36) | 1A79039BA80C3624 |
| `eval/ssb/sealed.jsonl` | 863F86E0098EC5DB |
| `eval/ssb/smoke_questions.jsonl` | 1884F3A14D826B1E |
| `eval/phase312/sealed_questions.jsonl` (64) | D14D92603E127783 |
| `eval/phase312/arabic_questions.jsonl` (11) | 39CCC4A6D0AA9FEB |
| `eval/phase313/basic_questions.jsonl` (9) | 6CDFBE513AFC52CD |

These are **historical regression suites**, not independent generalisation evidence. They were not modified.

## 4. Environment facts that affect the directive

* `D:\backups\sealed_human\` **does not exist** - the supplied sealed-human procedure is unavailable.
* The isolated development project `rag-dev37` and its prefixed resources have **not** been created yet. Development isolation is therefore **not established** (G0 open).
* A Qdrant snapshot may only be created with explicit user approval (the directive itself says so). The existing backup at `D:\backups\deploy-1.0.19-20261219-170914` contains a Qdrant snapshot from the 1.0.18-era deployment; whether it is compatible with the current collection must be verified before restoring it into a clone.
* Production vLLM inference may be used only as an optional read-only service; deterministic mocks are the default for tests.

## 5. Existing architecture (verified)

One FastAPI application with a document lane (hybrid retrieval, rerank, parent
expansion, citations) and a structured SSB lane (DuckDB tables, deterministic
inventory/history/proximity/coverage branches), sharing roles, provenance and
answer states. The evidence/planning layer from Phases 3.4/3.5 exists as
additive modules (`app/evidence`, `app/planning`) and is **not** wired into the
chat answer path.

## 6. Known defects and limitations carried in

* Cross-lingual EN->AR retrieval weak (reranker scores below the gate).
* 49 SSB observation documents `needs_review` (script-unaware quality checks).
* Two simultaneous users: p95 about 31 s.
* Structured-table role scope undecided.
* Noisy source names; invalid identifiers reported, never repaired.
* The evidence/planning layer is not integrated; no independent evaluation set for it exists.

## 7. Gate status at this checkpoint

| Gate | Status |
|---|---|
| G0 baseline and isolation | **PARTIAL** - baseline recorded; `rag-dev37` isolation not created; sealed-human data absent |
| G1 evidence integration | NOT STARTED |
| G2 coverage / corrective retrieval | NOT STARTED |
| G3 independent evaluation | NOT STARTED (datasets not frozen) |
| G4 security and performance | NOT STARTED |

## 8. What must happen next

1. Create the isolated `rag-dev37` environment (Postgres clone from a verified backup, separate Redis, Qdrant clone from an approved snapshot) and verify no production resource is mounted.
2. Freeze and hash the independent development/validation/sealed sets (180 questions) before any feature work.
3. Wire the ledger and verifier into `QueryPipeline` in `observe` mode, then coverage, then one corrective retrieval attempt, each with tests.
4. Run the historical suites and the independent sets; run the sealed set exactly once at the end.

This checkpoint delivered the baseline only; Phases 3.7-3.10 implementation is not complete.
