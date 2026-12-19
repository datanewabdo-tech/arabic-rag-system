# Phases 3.7-3.10 - claims register

| ID | Claim | Evidence | Test/eval | Source | Commit | Dataset hash | Classification |
|---|---|---|---|---|---|---|---|
| C1 | The verifier runs on every chat answer with `VERIFIER_MODE` | `apply_verification` called in `QueryPipeline.answer`; 8 unit tests | `test_phase37_integration.py` | `backend/app/generation/pipeline.py` | 9b84b34 | - | VERIFIED (unit) |
| C2 | Observe mode has no user-visible effect | test asserts text/state/sources unchanged | same | same | 9b84b34 | - | VERIFIED |
| C3 | Enforce mode removes only unsupported sentences and never upgrades | enforce tests | same | same | 9b84b34 | - | VERIFIED (unit); mode disabled |
| C4 | Coverage is attached to retrieval and the answer | `SearchResult.coverage`, `Answer.coverage`, SSE field | `test_coverage_is_propagated...` | `search.py`, `pipeline.py`, `chat.py` | 9b84b34 | - | VERIFIED (unit) |
| C5 | Corrective retrieval is one bounded attempt, shadow by default | code path; no LLM; same permissions | none exercised | `pipeline.py` | 9b84b34 | - | PARTIALLY VERIFIED |
| C6 | The investigation CLI is bounded (max 6 tools) and role-filtered | `make_plan` cap; probe trace with 4 tools | `test_planner.py`; probe | `planning/planner.py` | 9b84b34 | - | VERIFIED |
| C7 | Existing retrieval did not regress | 25/25, 36/36, 100/100 automated | runs | eval results | 9b84b34 | 378A…, 1A79…, CA1B… | VERIFIED (regression only) |
| C8 | Independent generalisation was evaluated | - | - | - | - | - | NOT TESTED |
| C9 | Corrective retrieval helps more than it harms | - | - | - | - | - | NOT TESTED |
| C10 | No cross-user evidence leakage | ledger is request-scoped; no shared cache added | - | `evidence/model.py` | 9b84b34 | - | PARTIALLY VERIFIED (by construction; no concurrency run) |
| C11 | The system is production ready | - | - | - | - | - | NOT CLAIMED (development candidate only) |
