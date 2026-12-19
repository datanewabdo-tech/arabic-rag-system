# Phases 3.2-3.6 - deployment readiness

## Recommendation: NOT READY for deployment (CONDITIONAL at best)

The candidate is a development build of a partially completed program. It is
safe to keep deployed 1.0.19 running; the candidate is not proposed for
deployment.

| Criterion | Status |
|---|---|
| Existing tests pass | yes: 564 passed / 57 skipped |
| New tests pass | yes: 14 |
| No unexplained regression | yes (new modules are not in the answer path) |
| Concurrency verified | unchanged from 1.0.19 (race fixed there) |
| Clean build reproducible | candidate `1.0.20-candidate` built from `977c71e`; clean-clone hash not re-run for this commit |
| Evidence model complete | no: in-memory only, no relational tables |
| Verifier in the answer path | no |
| Planner in the answer path | no |
| Cross-lingual calibration | not changed (needs the approved experiment) |
| Evaluation of the new layer | unit + integration probes only |
| Migrations | none; revision `5d2c9a7b41e0` |
| Production untouched | yes: `rag-backend:1.0.19` = `sha256:4007a1d9e6bb…` |

## Gates before any deployment

1. Wire the verifier into `QueryPipeline` with a one-correction budget and measure the 25/100/sealed sets.
2. Attach `Coverage` to `SearchResult` and the SSE payload.
3. Implement the single corrective retrieval attempt.
4. Relational evidence migration on a clone (if approved).
5. LLM planner only after prompt-injection tests.
6. Independent evaluation set for the new tools.
7. Deployment authorization.

## Rollback

Nothing to roll back: no deployment and no data change. If the candidate were deployed later, rollback is `RAG_BACKEND_IMAGE=rag-backend:1.0.19`, recreate api/worker, restart frontend, with no data step.
