# Phases 3.7-3.10 - decisions log (append-only)

## D-3.7-1 - Baseline first, no feature code before isolation and frozen datasets

* Decision: stop at the baseline checkpoint until the `rag-dev37` isolated
  environment exists and the independent evaluation sets are frozen and hashed.
* Alternatives: implement the verifier integration immediately and create the
  evaluation sets afterwards.
* Reason: the directive's own G0 gate requires verified isolation and frozen,
  hashed datasets before implementation; creating questions after seeing the
  implementation would bias them.
* Safety: no production change; no evaluation-set edit.
* Reversibility: fully reversible (nothing implemented).
* Tests: none yet.

## D-3.7-2 - Historical suites are regression suites, not independent evidence

* Decision: the 25/36/100/Arabic/sealed sets already used in earlier phases are
  recorded as regression suites only; new independent development, validation
  and sealed sets will be required.
* Alternatives: reuse the existing sealed 64-question set as the sealed set.
* Reason: it has been run and reviewed before, so it no longer demonstrates
  independent generalisation.
* Safety: no dataset modified.
* Reversibility: n/a.
* Tests: n/a.

## D-3.7-3 - Staged flags: verifier observe, corrective shadow by default

* Decision: `VERIFIER_MODE=observe` and `CORRECTIVE_RETRIEVAL_MODE=shadow` in the candidate; enforce/on only after independent validation.
* Alternatives: enabling enforce/on immediately.
* Reason: the pre-registered gates (false-trigger <= 10 %, more helped than harmed, no supported-content loss) were not measured; enabling them would violate the gates.
* Safety: observe changes nothing user-visible; shadow records only.
* Reversibility: one environment variable each.
* Tests: test_phase37_integration.py.

## D-3.7-4 - Corrective retrieval broadens the corpus filter only

* Decision: the single corrective attempt re-runs the same query with the same permissions without the corpus filter.
* Alternatives: LLM query rewriting (forbidden by the directive), translation retry (extra LLM call, not deterministic).
* Reason: deterministic, bounded, no threshold change, no new model.
* Reversibility: mode `off`.
