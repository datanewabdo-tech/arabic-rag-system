# Phases 3.2-3.6 - evaluation report

## 1. What was evaluated in this pass

| Item | Method | Result |
|---|---|---|
| Evidence ledger | unit tests | 8 passed (types, times, provenance, coverage EN/AR, summary) |
| Claim verifier | unit tests | supported answer passes; unsupported number, identifier and citation rejected; `supported_only` removes only the bad sentence; report text |
| Tool registry | unit tests | 9 tools, every contract present, read-only, permission `chat` |
| Bounded planner | unit tests | simple questions avoid planning; multi-part combines 4 tools; dedupe; <= 6 calls; invalid args/unknown tools recorded not raised |
| Planner integration | read-only probe on production data | inventory 0.67 s; 4-tool vessel investigation 3.9 s; proximity with parsed 72 h / 120 min / 500 km |
| Full backend suite | container | **564 passed, 57 skipped** |

## 2. Existing evaluation baselines (unchanged, not rerun)

| Set | Last verified result |
|---|---|
| Public SSB 25 | 25/25 |
| Vessel inventory 36 | 36/36 |
| Production 100 | 99/100 automated; frozen 79; re-review 90 |
| Sealed set 64 | 1.0.12 11 / candidate 50 |
| Arabic targeted 11 | 11/11 |

They were not rerun on this branch because the new modules are not in the answer
path and cannot change chat answers. This is stated rather than claimed as a
fresh evaluation.

## 3. Missing evaluations

* No independent evaluation set for the ledger/verifier/planner.
* No retrieval metrics (precision/recall/MRR/nDCG) for Phase 3.2.
- No cross-lingual calibration experiment (thresholds unchanged).
* No prompt-injection test (no LLM planner yet).

## 4. Ground truth

The planner results are computed from the source tables (inventory counts,
identifier matches, haversine distances), not from an LLM. Narrative answers
remain under human review in the existing review files.
