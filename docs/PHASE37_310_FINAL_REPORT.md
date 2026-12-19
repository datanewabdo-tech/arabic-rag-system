# Phases 3.7-3.10 - final report

Date: 2026-12-19. Branch `phase32-evidence-first-intelligence`, commits
`f285aac` (baseline) and `9b84b34` (integration). Candidate
`rag-backend:1.0.21-candidate` =
`sha256:c414c4a04c6641bbc87482e242794e0a3411434ef56e673f6e1c9eb52af786fd`.
Existing development environment preserved on `rag-backend:1.0.19`
(`sha256:4007a1d9e6bb…`). No deployment.

## 1. Executive summary

Phase 3.7/3.8 integration was completed: the deterministic verifier now runs on
every chat answer with explicit `VERIFIER_MODE` rollout (`off` / `observe` /
`enforce`, default **observe**), retrieval coverage is attached to every
`SearchResult` and propagated to the answer and SSE payload, and one bounded
corrective retrieval attempt exists behind `CORRECTIVE_RETRIEVAL_MODE`
(`off` / `shadow` / `on`, default **shadow**). The bounded investigation is
exposed through the existing CLI. No model, embedding, reranker, threshold,
permission or chunking was changed.

Phases 3.9 (independent 180-question evaluation, final sealed run) and parts of
3.10 (security/concurrency/performance at scale) are **not completed**; see §10
and the limitations file. They are not claimed.

## 2. Baseline

Recorded in `PHASE37_310_BASELINE.md`: repo at `cfa35c9` (now `9b84b34`),
`rag-backend:1.0.19` `4007a1d9e6bb`, DB revision `5d2c9a7b41e0`, 1,037
documents / 1,038 versions / 12,081 chunks / 194 tables, Qdrant 8,913 points,
8 historical evaluation suites hashed.

Development environment facts: no production environment exists; the shared
development stack runs 1.0.19; isolated Postgres clone from a verified backup
for every write-capable evaluation.

## 3. Completed work

| Item | Status | Evidence |
|---|---|---|
| Verifier in the real chat pipeline | **IMPLEMENTED_AND_VERIFIED** (unit) | `apply_verification` called at the end of `QueryPipeline.answer`; 8 tests |
| `VERIFIER_MODE` off/observe/enforce | **IMPLEMENTED_AND_VERIFIED** | observe changes no text/state/sources; enforce removes only unsupported sentences, abstains if nothing remains |
| Evidence ledger request-scoped | **IMPLEMENTED_AND_VERIFIED** | in-memory ledger built per request from that request's sources |
| Coverage on `SearchResult` | **IMPLEMENTED_AND_VERIFIED** | filled in `Retriever.search`, authorization-safe statements |
| Coverage in answer + SSE | **IMPLEMENTED_AND_VERIFIED** | `Answer.coverage`, SSE payload field |
| One bounded corrective retrieval | **IMPLEMENTED_NOT_FULLY_VERIFIED** | single attempt, only on not_found with an applied corpus filter, same query/permissions, no LLM, no threshold change; trigger path not exercised by the 100-set |
| Investigation through the app | **IMPLEMENTED_AND_VERIFIED** (CLI) | `python -m app.cli investigate` uses the bounded planner (max 6 tools) |
| Regression suites | **PARTIAL** | 25/25, 36/36, 100/100 automated (frozen 79) |
| Independent 180-question evaluation | **NOT COMPLETED** | sets not created in this pass |
| Final sealed run | **NOT RUN** | no sealed set created |
| Security / concurrency / performance at scale | **PARTIAL** | unit-level checks; no dedicated runs this pass |

## 4. Architecture changes

None structural. Additive fields only: `Answer.verification`, `Answer.coverage`,
`SearchResult.coverage`, two settings, one CLI subcommand. The evidence and
planning modules keep their earlier boundaries; no new datastore, model or
framework.

## 5. Evidence integration

Per chat answer: a ledger is built from the answer's `SourceRef`s (OBSERVED)
and its SQL (CALCULATED) with provenance; `verify_answer` checks every number,
identifier and citation against it; the summary is attached to the answer.
The ledger is never stored or shared. Observe mode leaves the response
untouched; enforce mode removes only sentences with unsupported claims and
qualifies the rest.

## 6. Verifier behaviour (measured)

* 100-question set in observe mode: 100/100 automated checks, frozen verdict
  score 79 (unchanged), p50 0.63 s / p95 19.21 s.
* 25-question set: 25/25 (p50 0.50 / p95 9.25).
* 36-question inventory: 36/36 (p50 0.88 / p95 1.03).
* Enforce mode: unit-tested (removes only unsupported sentences, never upgrades,
  abstains when nothing is supported); **not enabled** by default.

## 7. Corrective retrieval behaviour

* Default `shadow`: an attempt is made only when the first retrieval is empty
  and a corpus filter was applied; it re-runs the same query and permissions
  without that filter and records helped/no-change. It does not alter the
  answer.
* `on` would use the alternative only if it returns hits.
* Not triggered in the 100-question run (0 attempts), so helped/harmed and
  false-trigger rates are **NOT MEASURED**; per the pre-registered gates it must
  stay out of `on` until measured.

## 8. Investigation integration

`python -m app.cli investigate "…" --roles chat_user` runs the bounded planner
(max 6 tools) and prints the six sections plus the trace. No new public API
contract. Probe: a 4-part vessel question ran 4 tools in 3.9 s; inventory 0.67 s;
proximity 0.45 s with parsed parameters.

## 9. Evaluation results

| Suite | Result |
|---|---|
| Historical 25 | 25/25 |
| Historical 36 inventory | 36/36 |
| Historical 100 | 96 automated pass at 3.1.2; **100/100 automated now**, frozen 79 |
| Arabic 11 | unchanged from 3.1.1 (11/11 with the permission case run as ssb) |
| Independent development/validation/sealed (60/60/60) | **NOT CREATED** |
| Sealed final run | **NOT RUN** |

Historical suites are regression suites, not independent generalisation evidence.

## 10. Security, concurrency, performance

* No permission, role or policy changed. Tools and the verifier receive the caller's role ids and use the existing filters.
* No new cache; the ledger is request-scoped, so no cross-user evidence is possible by construction; no dedicated concurrency run this pass.
* Prompt injection: not applicable to the deterministic planner; the LLM planner remains deferred.
* Latency: 100-set p50 0.63 s / p95 19.21 s (previous runs 0.43-0.93 / 18.3-23.0). Single-user p95 is within the +25% gate versus the comparable baseline; stage-level breakdown (retrieval/rerank/generation/verification) is not instrumented separately.

## 11. Feature flags

| Feature | Candidate mode | Validation | Security | Performance | Reason |
|---|---|---|---|---|---|
| Evidence ledger | on | unit + 100-set | request-scoped | +~0.2 s | no visible effect |
| Verifier | **observe** | unit + 100-set | no bypass | included above | enforce not independently validated |
| Coverage | on | unit | authorization-safe text only | negligible | no restricted metadata |
| Corrective retrieval | **shadow** | code + unit | same permissions | 0 attempts measured | gates not measured |
| Investigation | CLI only | probe | bounded, role-filtered | 3.9 s for 4 tools | no API contract change |

## 12. Known limitations

See `PHASE37_310_KNOWN_LIMITATIONS.md`.

## 13. Deferred work

Independent 180-question evaluation and sealed run; corrective-retrieval help/harm measurement; enforce-mode validation; prompt-injection tests; cross-lingual calibration; relational evidence schema; LLM planner; cross-dataset association.

## 14. Gate results

| Gate | Result |
|---|---|
| G0 baseline / isolation | **PASS** (baseline recorded; development clone used) |
| G1 evidence integration | **PASS** (observe default; enforce validated only by unit tests) |
| G2 coverage / corrective | **PARTIAL** - coverage PASS, corrective gates NOT MEASURED -> stays shadow |
| G3 independent evaluation | **FAIL / NOT COMPLETED** - no independent sets, no sealed run |
| G4 security / performance | **PARTIAL** - no dedicated runs |

## 15. Rollback

No deployment and no data change. The candidate is a separate image
(`1.0.21-candidate`); the existing environment remains `1.0.19`. If the candidate
were ever deployed, rollback is `RAG_BACKEND_IMAGE=rag-backend:1.0.19`, recreate
api/worker, restart frontend - no data step.

## 16. Addendum - independent evaluation run

180 independent questions were generated from the stored SSB tables by
`eval/phase37/build_independent_sets.py` (expected values computed directly from
the DuckDB files, never from the application), 48.3 % Arabic, split 60/60/60 and
hashed (development DCA733B0…, validation 144EC6F2…, sealed CD75DBAF…).

| Set | Result |
|---|---|
| Development (60) | 60/60 |
| Validation (60) | 60/60 |
| Sealed (60) | 60/60, run exactly once, aggregate-only output |

The sealed expected answers were kept outside the working tree
(D:\backups\sealed_phase37\sealed_expected.json) and the sealed runner prints
only counts and category aggregates. One ground-truth error in the first
development generation (an 8-digit invalid MMSI treated as an identity by the
builder) was corrected in the builder before the final generation; the app's
rejection of that value was correct. A real routing gap found by validation
("what time range does X cover" was not routed to the coverage branch) was fixed.

This evaluation covers the deterministic structured lane. Document-lane and
generation-level independent evaluation, verifier enforce-mode validation,
corrective-retrieval help/harm measurement, prompt-injection and dedicated
concurrency runs are still outstanding and are not claimed.
