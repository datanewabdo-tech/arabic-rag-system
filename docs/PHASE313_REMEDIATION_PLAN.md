# Phase 3.1.3 - remediation plan

Active development baseline after this deployment: **rag-backend:1.0.18**
(`sha256:3d30932c0811…`). Production image 1.0.12 is preserved for rollback.

Branch to create: `phase313-concurrency-and-arabic` (separate branch; the sealed
set stays unchanged and is not used for tuning).

## 1. Fix the `llm_cache` concurrency race - DONE (abf38b0)

* **Evidence:** `backend/app/ingestion/enrich.py:341` `session.merge(...)`;
  `IntegrityError ... llm_cache_pkey` under two simultaneous users.
* **Fix:** insert with `INSERT ... ON CONFLICT (key) DO NOTHING` (PostgreSQL) or
  catch the unique violation and re-read the row; keep the cached output.
* **Test:** two concurrent completions with the same prompt hash must both
  return the same output and neither may fail; an API-level two-user test.
* **Acceptance:** the two-concurrent-user 100-question run has zero
  `IntegrityError`, p95 recorded.

## 2. Sealed-set failures (14) - investigate, do not tune on the sealed set

Groups: Arabic phrasing coverage (counts, ambiguity, conflicts), name-specific
ambiguity counts, direct IMO-conflict questions, shared-IMO listing, Arabic
proximity with a radius but no coordinates, "is X searchable" documentation
questions, "what time range" coverage questions, and one check that required an
English word in an Arabic answer.
Method: build a **new independent** set for development, keep the sealed set for
final confirmation only, and re-run it once at the end.

## 3. Arabic question handling

New independent Arabic evaluation set (not the sealed one, not the 11-question
suite) covering routing phrasings; fix the routing gaps it demonstrates.

## 4. The eight identity caveats

Review each: `stats_gaps_en`, `ds_vessel_ar`, `p_narr_dest_en`,
`p_narr_sanctions_en`, `p_narr_egypt_en`, `p_id_ambiguous_en`,
`p_cd_sightings_en`, `p_ds_sightings_en`. For aggregate deterministic answers,
include the identifier evidence in the answer (e.g. `MMSI …`) so the post-check
has a basis, or suppress the caveat only when the computation is provably
identifier-backed. Never weaken the name-only rule.

## 5. Script-aware validation for Russian, Ukrainian and Persian records

* **Evidence:** 49 observation documents are `needs_review` with reason
  "implausible characters"; 41 contain Cyrillic; the text is readable
  Russian/Ukrainian; 2 have Persian letters, 1 Persian digits; their metadata
  says `en`.
* **Work:** make the plausibility/quality check script-aware (count valid words
  per detected script, detect language properly), re-evaluate those documents,
  and only then decide whether they become searchable. This is a corpus-quality
  change and needs its own evaluation and approval.

## 6. Structured-table permission design

Prepare the decision from the five options in `PHASE312_REVIEW_FOLLOWUP.md` §7
with security implications and a recommended option; **no permission change
without explicit authorization**.

## 7. Regression and performance

Re-run the full suite, the 25- and 100-question sets, the vessel inventory, the
Arabic suite and the sealed set once at the end; record p50/p95 cached and
uncached, one and two users.

## 8. Suggested order

1 (race) -> 2/3 (routing + Arabic) -> 4 (caveats) -> 7 (regression) -> 5
(script-aware validation, separate approval) -> 6 (permission decision, separate
approval).
