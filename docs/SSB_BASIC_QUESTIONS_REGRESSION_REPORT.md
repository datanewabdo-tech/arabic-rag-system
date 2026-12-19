# Basic SSB questions - regression report

Branch `phase313-concurrency-and-arabic`, code + tests not deployed.
Runs use an isolated clone of the production database; Qdrant, LLM and storage
are production read-only.

## 1. Suites

| Suite | Result |
|---|---|
| Backend unit suite | **550 passed, 57 skipped** |
| Public SSB set (25) | **25/25** (p50 0.64 s, p95 9.81 s) |
| Vessel inventory set (36) | **36/36** (p50 0.88 s, p95 1.15 s) |
| Basic-questions regression set (9) | **8/9** (p50 1.7 s, p95 12.77 s) |

## 2. Basic-questions set

| id | Question | Result |
|---|---|---|
| basic_inv_en | Show all available SSB vessels | **PASS** - deterministic inventory |
| basic_inv_ar | اعرض جميع السفن المتاحة في SSB | **PASS** |
| inv_variant_en | List all ships in the SSB data | **PASS** - name inventory (782) |
| inv_variant_ar | جميع السفن في SSB | **PASS** |
| basic_deception_ar | ما أساليب الخداع البحري التي يعرضها التقرير؟ | **PASS** - cites the Houthi report |
| deception_en | What maritime deception methods does the report describe? | **FAIL** - cross-lingual retrieval returns no evidence |
| missing_report | What does the ZORBAX-9 confidential annex say about vessel deception? | **PASS** - abstains |
| missing_evidence | What deception methods are recorded for MMSI 999999999? | **PASS** - abstains |
| conflict_identities | Are there conflicting identifiers associated with a vessel? | **PASS** - 4 conflicts |

The one failure is a documented cross-lingual limitation (English question,
Arabic source), not a regression: the same behaviour was measured in Phase 3.0
and no threshold was changed.

## 3. Required regression areas

| Area | Coverage | Result |
|---|---|---|
| English vessel inventory | basic_inv_en, inv_variant_en, unit tests | pass |
| Arabic vessel inventory | basic_inv_ar, inv_variant_ar, unit tests | pass |
| English deception question | deception_en | fail (retrieval) |
| Arabic deception question | basic_deception_ar | pass |
| Similar wording | inv_variant_en/ar | pass |
| Authorized role | all runs as `chat_user` | pass |
| Unauthorized role | `test_unauthorized_role_gets_no_counts`; deployed `ssb` probe | no SSB data |
| Empty inventory | `test_all_vessels_empty_inventory_is_explicit` | pass |
| Missing report | missing_report | pass (abstain) |
| Missing evidence | missing_evidence | pass (abstain) |
| Conflicting identities | conflict_identities + `test_phase311_identity.py` | pass |
| Exact failing questions | basic_inv_en, basic_deception_ar | pass |

## 4. Compared with Phase 3.1.2

The 25-question and 36-question sets are unchanged (25/25, 36/36); the unit
suite grew from 547 to 550; no previously passing question in these sets
regressed.

## 5. Known limitations

* Cross-lingual reranker calibration (the English deception variant).
* No production credentials, so role checks use the real role rows via the CLI.
* The transient LLM outage that produced the original error message is
  operational and cannot be reproduced deterministically.
