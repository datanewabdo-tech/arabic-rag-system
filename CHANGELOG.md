# Changelog

## 1.0.24-candidate (development candidate, not deployed) - 2026-12-20

Base: `cd37d33` (`phase32-evidence-first-intelligence`). No production deployment.

### Fixed

- **ind011 (vessel-events time range)**: a time-range question about a maritime
  dataset now routes to the deterministic SSB coverage handler instead of the
  document/SQL lane. The handler already knew the answer
  (`vessel-events coverage (376 records)`, both `occurred_at` and `sent_at`
  ranges). Same fix for the Arabic form.
- **Coverage with malformed timestamps**: one bad timestamp no longer aborts the
  whole coverage answer; it is skipped and counted in the output.
- **Proximity near the antimeridian**: the spatial grid now wraps longitude
  cells, so a near pair across ±180° is found (haversine distance was already
  correct). Time tolerance stays inclusive; invalid coordinates are skipped.
- **Unrelated vessel rows in SQL answers**: a SQL result whose MMSI/IMO values
  do not all belong to the identifier in the question is rejected and retried
  (then falls back to text), instead of being presented as evidence.
- **Forged evidence records in retrieved text**: passages that impersonate an
  evidence ledger, a source identifier or a system turn are dropped before
  generation (the surrounding factual sentences are kept). One prompt-injection
  case that previously answered with the injected value now passes.

### Added

- Deterministic routing fast path for unambiguous structured questions; it
  makes no LLM call. Measured on 15 paraphrased SSB questions: identical routes
  (15/15), router LLM calls 9 -> 5, routing p50 273 ms -> 0.05 ms.
- Verifier claim classes (`SUPPORTED`, `UNSUPPORTED`, `CONTRADICTED`,
  `UNCERTAIN`) in the verification summary, plus a labeled 40-claim bilingual
  verifier set and a Qwen-judge measurement.
- Independent 180-question bilingual document-lane set (60 development /
  60 validation / 60 sealed) built from the corpus manifest and ground truth,
  with an aggregate-only sealed runner.
- 40 adversarial prompt-injection cases, three-role authorization checks, and
  100-request concurrency with queue-vs-compute accounting.
- 40-case corrective-retrieval probe matrix.

### Evaluated (development stack, not deployed)

- Full backend + eval test suite: **596 passed, 82 skipped, 0 failed**.
- SSB 25-question set: **25/25**; vessel inventory 36-question set: **36/36**.
- Verifier (120 structured questions, observe vs enforce): expected pass
  **120/120 both**, unsupported-claim survival 0.0, 0 false removals, 0 false
  approvals, 0 false refusals, citations 120/120; p95 1.45 s observe / 1.36 s
  enforce.
- Document lane (independent, from the corpus manifest): development
  **45/60 (75%)**, validation **41/60 (68.3%)**; citation precision 0.911 /
  0.890; language match 0.933 / 0.917; Arabic pass 61.5% / 54.2% vs English
  85.3% / 77.8%; correct abstention 1.0; permission leaks 0.
- Semantic verifier on 40 labeled claims: deterministic **42.5%** accuracy
  (11 false approvals), Qwen judge **82.5%** (EN 90%, AR 75%, 3 false
  approvals, p95 0.83 s/claim).
- Corrective probe (40 cases): 21 triggered, 9 false triggers, 12 helped,
  6 harmed, roles always identical, explicit restrictions blocked 4/4.
- Prompt injection (40 cases): injected marker present **0**, system prompt
  leaked 0, citations valid 40/40, language 40/40, legitimate fact retained
  32/40.
- Concurrency (100 requests, 3 users): 100 completed, 0 errors, 0 OOM,
  p50 9.0 s / p95 18.9 s / p99 19.3 s, 5.13 rps; queue/overhead p95 14.0 s.

### Known limitations

- Document-lane acceptance targets (citation precision >= 95%, language match
  >= 98%, zero unsupported claims) are **not met**; Arabic/cross-lingual
  retrieval is the main weakness.
- `VERIFIER_MODE=observe` and `CORRECTIVE_RETRIEVAL_MODE=shadow` remain the
  defaults: enforce/corrective criteria were not met.
- The verifier is deterministic and lexical; it cannot prove semantic
  entailment. The Qwen judge is better but not independent enough to promote.
- The GPU has 3.08 GiB KV cache (22,416 tokens, 2.74x concurrency at 8,192
  tokens); performance at 100 concurrent requests is queue-limited.
- Sealed evaluations are reported in the final engineering report only.
