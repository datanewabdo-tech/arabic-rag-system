# SSB Phase 2.1 - independent validation

Audit of the Phase 2 claims against the code, tests, preserved run outputs and
source data. No code was modified. Sealed items were not run or inspected.

## 1. Starting state (verified)

| Item | Value |
|---|---|
| Branch | `fix/phased-final-readiness` |
| Commit | `e9e6b0f` (Phase 2), on `13c414e` (Phase 1 pilot) and `25c74ef` |
| Working tree | only the pre-existing `tmp_set_image.py` modification and untracked evaluation artefacts |
| Running backend | `rag-backend:1.0.7` = `sha256:394d560cd810...` (api + worker) |
| Running image contains SSB code? | **No** (`/app/app/ssb` absent; `permission_filter` has no corpus argument) |
| Deployed image source | commit `ce6317c` (Phase D), not `e9e6b0f` |
| Sealed files | `eval/phaseb/sealed_v2.jsonl` sha256 `6575DA...C25CD7` (unchanged); `eval/ssb/sealed.jsonl` unmodified in git |

## 2. Claim-by-claim verdicts

| # | Claim | Evidence found | Verdict |
|---|---|---|---|
| 1 | "Development SSB evaluation: 20/22 English questions passed" (audit request) | no recorded run is 20/22: 8/10, 9/10, 16/22, 21/22, 1/1, and 22/22 on the independent re-run; 20 is the number of English items, not passed items | **CONTRADICTED** |
| 2 | "22/22 public SSB evaluation with the final code" | independent full re-run in this audit: 22/22 | **VERIFIED** (the original 22/22 was assembled from a 21/22 run + one re-run item; this audit ran the whole set) |
| 3 | "Arabic evaluation: selected Arabic questions passed" | `ds_ar` and `vessel_count_ar` pass (audit run); only 2 Arabic items exist | **PARTIALLY VERIFIED** - true for those items, not broad Arabic coverage |
| 4 | Existing-source regression 22/24 | `eval/phaseb/results/live_24_phase2_final.json` (final code, Phase 2) | **VERIFIED** (not re-executed in 2.1) |
| 5 | Abstention 12/12 | `eval/phaseb/results/readiness_abstention_phase2.json` | **VERIFIED** (not re-executed in 2.1) |
| 6 | Completeness 12/13 | `eval/phaseb/results/readiness_completeness_phase2.json` | **VERIFIED** (not re-executed in 2.1) |
| 7 | Full suite 417 passed / 51 skipped / 1 failed | full run in Phase 2; the failure reproduced in this audit | **VERIFIED** |
| 8 | The failing test is pre-existing | parsing code and test unchanged since old commits; empty diff `13c414e..e9e6b0f` for parsers; same failure in Phase C and D runs | **VERIFIED** (see failure analysis) |
| 9 | Cross-dataset joins limited to exact identifiers | `app/ssb/query.py` cross branch matches `vessel_key`/MMSI only and labels time-window counts as associations | **VERIFIED** |
| 10 | Authenticated concurrency isolation not fully tested | confirmed: no credentials available and no isolated environment; see the security audit | **VERIFIED** (remains NOT TESTED) |
| 11 | Sealed SSB evaluation not executed | no sealed result file exists; sealed file unmodified | **VERIFIED** |
| 12 | The new SSB code is not in the running image | image inspection: no `app/ssb`, no corpus filter | **VERIFIED** |
| 13 | No existing main-corpus data modified | 14 non-SSB documents / 15 versions, 915 main points, sealed hashes unchanged, backup checksums | **VERIFIED** for documents/indexes; the `llm_cache` table grew by 251 rows from evaluation runs (runtime caching, no document data) |
| 14 | 51 `needs_review` versions | database count: 51 versions, 55 units | **VERIFIED** |
| 15 | Plausibility correction: 51 of 55 units accepted, 4 rejected | re-executed in this audit with the current code | **VERIFIED** |
| 16 | "Tracked vessels: 24 records, 22 distinct MMSI, 23 IMO" | source: 24 records, **23** distinct MMSI, 23 IMO; 22 is the distinct MMSI among the fixes | **PARTIALLY VERIFIED** - the sentence does not say which universe the 22 refers to |
| 17 | MSC LEA II distance 1,921.665 km | independent haversine over `fixes.csv` | **VERIFIED** |
| 18 | Per-vessel median 51.0, max 4,869 | independent computation | **VERIFIED** |
| 19 | 1 AIS fix within 5 km of 31.9, 34.4 | independent computation | **VERIFIED** |
| 20 | 197 `ais_gap` events | independent count in `vessels/events.jsonl` | **VERIFIED** |
| 21 | "13 PASS, 2 PARTIAL, 1 NOT TESTED" readiness count | my own re-assessment in `SSB_PHASE21_INGESTION_READINESS.md` grades concurrency as NOT TESTED rather than PARTIAL; the rest is consistent | **PARTIALLY VERIFIED** |

## 3. Claims without supporting evidence

* "20/22 English" - no artefact supports it (contradicted, §2 row 1).
* The original "22/22" - correct value, but the report does not disclose that it
  was assembled; this audit provides the single-run evidence.
* "Arabic evaluation: selected Arabic questions passed" - the report gives no
  question list; this audit names the two items.

## 4. Facts, inferences, recommendations

* **Facts:** the tables above, the run artefacts, the counts, the git history.
* **Inferences:** that the "20/22" figure came from misreading "20 English
  items" - plausible, not provable from the artefacts.
* **Recommendations:** (a) always report the number of items, language split and
  the exact run file; (b) label the vessel-identity counts by universe
  (vessel table vs. fixes); (c) close the concurrency gap with an isolated
  authenticated test before relying on it; (d) run the sealed set only as a
  final independent comparison, with the safeguards in §5.

## 5. Sealed evaluation - safe execution procedure (NOT executed)

`eval/ssb/run_ssb_eval.py` reads whatever `--dataset` it is given and prints only
`id`, route, `not_found`, seconds and failed check **names**; it writes a JSON
that contains the questions and answers.

Safeguards for an authorised run:

1. Run inside the api container with the code overlay; never pipe the console
   output of the sealed dataset into a shared log.
2. `--dataset sealed.jsonl --label sealed_<date>`, output file kept in a
   restricted directory, not committed, and deleted or access-restricted after
   the aggregate is recorded.
3. Report only the aggregate (n passed / n total). Do not paste the JSON into
   any document.
4. Do not change the sealed file or its expected values; do not use the results
   to tune prompts, thresholds or code.
5. Verify the file's hash before and after.
