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

## 2026-12-19 - checkpoint 3: independent evaluation

* Phase: 3.9.
* Task: build 180 independent questions (60 development / 60 validation / 60 sealed), hash them, run development and validation, run the sealed set exactly once.
* Files changed: eval/phase37/{build_independent_sets.py, development_questions.jsonl, validation_questions.jsonl, sealed_questions.jsonl, run_sealed.py, sealed_results.json}; backend/app/ssb/query.py (coverage routing for "what time range" questions).
* Dataset hashes: development DCA733B0..., validation 144EC6F2..., sealed CD75DBAF... (full SHA-256 in PHASE37_310_RESULTS.json).
* Tests run: full backend suite (572 passed, 57 skipped); development 60/60; validation 60/60; sealed 60/60 (one run).
* Results: no failures. Sealed expected answers are outside the working tree (D:\backups\sealed_phase37\sealed_expected.json) and the runner prints aggregates only.
* Commit hash: this commit.
* Gate status: G3 PARTIAL (structured lane covered; document-lane and generation-level independent evaluation not covered). G4 PARTIAL.
* Outstanding issues: verifier enforce validation against independent ground truth, corrective-retrieval help/harm measurement, dedicated prompt-injection and concurrency runs.
