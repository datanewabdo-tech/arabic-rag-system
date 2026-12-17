# Phase 3.1.2 - final report

## A. Executive summary

**PASS** - the candidate is ready for independent review, with documented
limitations. All six corrective workstreams are implemented and verified:
global identity-safety post-check, bounded all-vessel proximity, answer-state
propagation, sample-versus-upstream accuracy, and the ambiguous-identity
inventory. The 100-question automated result is now **100/100**, in both a
cached run and a fully uncached run; the frozen-verdict score stays 79/100
(frozen file unchanged) and the Phase 3.1.2 re-review gives **90/100**. The
25-question public set (25/25), vessel inventory (36/36), NSPO (62, page 100)
and the new Arabic suite (11/11) are preserved. No production resource was
changed and the candidate is not deployed.

## B. Implementation changes

| File | Change |
|---|---|
| `backend/app/generation/identity_guard.py` (new) | deterministic identity post-check: confirmed / name-only / ambiguous / conflict categories from the identity index and the evidence text |
| `backend/app/generation/pipeline.py` | `_identity_post_check` applied to every route at the end of `answer()`; referent integrity refinements; proximity routing |
| `backend/app/generation/answer_state.py` | nine explicit answer states |
| `backend/app/ssb/query.py` | bounded all-vessel proximity, upstream vs sample answer, ambiguous-identity inventory, dataset-specific temporal coverage, registry-vs-Qdrant documentation inventory |
| `backend/app/ssb/inventory.py` | lightweight `name_identity_index`, dataset-scoped loading, Arabic-Indic/Persian digits |
| `backend/app/retrieval/search.py` | read-only `point_counts_for_version` |
| `backend/app/core/settings.py` | six bounded proximity settings |
| `backend/app/api/chat.py` | `answer_state` in the SSE payload (not persisted) |
| `backend/tests/test_phase312_identity_guard.py`, `test_phase312_proximity.py`, `test_phase31_routing.py`, `test_api.py` | new/updated tests |
| `eval/phase312/*` | Arabic targeted suite, candidate verdicts |

## C. Branch and commits

Base `phase311-identity-abstention` at `18d4315`; branch
`phase312-global-identity-safety`; code commit `ef8f44d`; reports committed
after it. The Phase 3.1.1 branch and its commits are untouched.

## D. Candidate image

| Item | Value |
|---|---|
| Tag | `rag-backend:1.0.16-candidate` |
| Digest | `sha256:4ff2836c8bdce19d9d6e707e8499b95d53edd816eba4b275c46ea4205e9c3254` |
| Source | commit `ef8f44d` |
| Runtime | Python 3.12.15, torch 2.15.0+cu132, cu132 flavour |
| Sample data | none |

Not deployed, not tagged as production. `rag-backend:1.0.12`
(`sha256:dcd7a733c9be…`) remains the production image.

## E. Test results

| Test | Result |
|---|---|
| Backend unit suite | 545 passed, 53 skipped |
| New identity-guard tests | 10 |
| New proximity tests | 16 |
| API/SSE answer-state test | passed on the isolated clone |
| Public SSB 25 | 25/25 |
| 100-question Run A (cached) | 100/100 automated; frozen 79; 8 real LLM calls, 137 cache hits |
| 100-question Run B (uncached) | 100/100 automated; frozen 79; 142 real calls; 198,196 prompt / 10,294 completion tokens |
| Vessel inventory 36 | 36/36 |
| NSPO | 62 companies, page 100 |
| Arabic targeted suite | 11/11 (10 as `chat_user`, 1 permission case as `ssb`) |
| Re-review (frozen + 3.1 + 3.1.2 verdicts) | 90/100 |

## F. Per-question changes

See `PHASE312_REGRESSION_RESULTS.md` §3. All seven previously failing items now pass; eight answers additionally carry a truthful identity caveat; no previously correct answer regressed.

## G. Cache behaviour

Run A is explicitly cached (137 hits, 8 calls); Run B is genuinely uncached after emptying `llm_cache` in the disposable clone only. Both give the same automated result and frozen score. Production cache untouched.

## H. Arabic and English

The new Arabic suite covers name-only identity, conflict inventory, ambiguity inventory, multi-dataset association, all-vessel proximity, MMSI inventory, vessel stats, documentation searchability, sample-vs-upstream, events near a position, GNSS not ingested and permission denial: 11/11. English equivalents are in the 100 set and unit tests. No reranker or retrieval calibration was changed.

## I. Performance

| Run | p50 | p95 |
|---|---|---|
| 1.0.12 baseline (cached) | 0.51 s | 17.43 s |
| 3.1.2 Run A (cached) | 0.93 s | 18.39 s |
| 3.1.2 Run B (uncached) | 1.29 s | 25.95 s |

The +0.4 s p50 is the identity index built per answer; uncached p95 is LLM-bound and below the 30 s target with little margin. Proximity and coverage operations are bounded (< 1 s at the default window).

## J. Known limitations

* The generic retrieval path still reports `not_retrieved` for absence and for permission, since it lacks authoritative metadata.
* The identity post-check can add a truthful but noisy caveat to multi-vessel aggregate answers.
* Names not present in the SSB structured data are outside the identity index.
* The all-vessel proximity default window is 24 h; older pairs need an explicit window.
* `p_ab_sanctioned_en` still clarifies (no referent exists in a standalone request), though follow-ups with an exact identifier now resolve.
* 49 SSB documents remain `needs_review`; the structured-table role scope decision remains open.
* 12 of the 100 questions are Arabic; the targeted suite mitigates but does not replace a full bilingual set.

## K. Production isolation

Production is unchanged: `rag-backend:1.0.12` on api/worker, `/api/health` 200, revision `5d2c9a7b41e0`, 1,037 documents, 12,081 chunks, 194 tables, 8,913 Qdrant points. All evaluations ran against a disposable clone, which was removed; no deploy, restart, migration or ingestion occurred. Details in `PHASE312_PRODUCTION_ISOLATION.md`.

## L. Recommendation

**PASS for independent review.** The remaining conditions are the documented limitations above; the next phase should not start Phase 3.2 cross-dataset joins until the structured-table scope and the answer-state coarseness are reviewed. Deployment requires separate approval.
