# Phases 3.7-3.10 - progress log (append-only)

## 2026-12-19 - checkpoint 1: baseline audit

* Phase: 3.7 (baseline).
* Task: read-only audit of repository, production state and evaluation suites.
* Files changed: docs only (`PHASE37_310_BASELINE.md`, this log, decisions log).
* Tests run: none new; the last backend suite at HEAD was 564 passed / 57 skipped.
* Results: production 1.0.19 (`4007a1d9e6bb…`) healthy, revision `5d2c9a7b41e0`, 1,037 documents / 12,081 chunks / 194 tables / 8,913 Qdrant points; 8 evaluation suites hashed.
* Commit hash: this commit.
* Gate status: G0 PARTIAL (isolation `rag-dev37` not created; `D:\backups\sealed_human` absent). G1-G4 NOT STARTED.
* Outstanding issues: isolated development environment, 180-question independent evaluation sets, verifier/coverage/corrective-retrieval integration, security and performance runs.

## 2026-12-19 - checkpoint 2: 3.7/3.8 integration

* Phase: 3.7, 3.8.
* Task: verifier rollout modes, coverage propagation, one bounded corrective retrieval, investigate CLI.
* Files changed: backend/app/{core/settings.py, retrieval/search.py, generation/pipeline.py, api/chat.py, cli.py}, backend/tests/test_phase37_integration.py.
* Tests run: full backend suite (572 passed, 57 skipped), 25-question set (25/25), inventory 36 (36/36), 100-question set (100/100 automated, frozen 79).
* Results: no regression; verifier default observe; corrective default shadow (0 attempts measured).
* Commit hash: 9b84b34.
* Gate status: G1 PASS (observe), G2 PARTIAL, G3 NOT COMPLETED, G4 PARTIAL.
* Outstanding issues: independent 180-question sets, sealed run, corrective help/harm measurement, enforce validation, dedicated security/concurrency/performance runs.
