# Phase 3.1.2 review follow-up

Read-only review, plus one local bug fix and one local performance change (items 1 and 5, both requested by the review). No deployment, no production change.
Branch `phase312-global-identity-safety`, code commit `7ed566b`, candidate
`rag-backend:1.0.17-candidate` = `sha256:954e79bfb6f6f9a404bdb091ea85aec2b33ac4ec51ed4a64c3e34a48910dda96`.
Production remains `rag-backend:1.0.12` (`dcd7a733c9be`).

## 1. Proximity

**The review is right: the engine was wrong.** Brute force on the same pool finds
the pair's closest observation at **105.247 km / 24.75 min**, while 1.0.16
reported 171.603 km / 120 min.

Cause: the two-pointer time window advanced the start pointer past fixes that
were still inside the next fix's window, so later fixes were never paired with
earlier ones. The unit tests were too small to expose it (the pair was always
found from the first fix of the earlier vessel).

Fix (`app/ssb/query.py`): a deque holds exactly the fixes in `[at, at+delta]`
per fix, and a spatial grid over that deque yields only neighbours within the
radius. Each unordered pair is checked once. A new property test compares the
engine with exhaustive search on 40 random pools (all pairs and distances must
match) and now passes.

**Exact definition of "candidates"**: the number of exact haversine computations
performed - unordered pairs of fixes from different vessel keys, inside the time
window, whose grid cells are within one cell (i.e. at most one radius apart).
`max_candidates` bounds this work and sets `truncated`.

| Request | Fix pairs inside window (all) | Engine candidates | Truncated | Closest pair (engine = brute force) |
|---|---|---|---|---|
| 24 h, 30 min, 2 km | 221,191 | 0 | no | none within 2 km |
| 72 h, 100 min, 50 km | 1,333,647 | 0 | no | none within 50 km |
| 72 h, 120 min, 500 km (cap 200k) | 1,523,660 | 200,001 | yes | 105.247 km / 24.8 min |
| 72 h, 120 min, 500 km (cap 5M) | 1,523,660 | 394,701 | no | 105.247 km / 24.8 min |

The counts differ from "all fix pairs in the window" because (a) the grid prunes
pairs farther than the radius before any distance is computed - 0 checks at
2 km and 50 km - and (b) the cap truncates at 500 km. The closest pair is found
in both capped and uncapped 500 km runs because the ordering is deterministic.

## 2. Identity inventory

**The 7 ambiguous names and 15 candidates** (candidate = one identity component,
union of valid MMSI/IMO across tracked-vessels, ais-contacts, area-contacts and
ship-sightings; fields: inventory id, valid MMSI set, valid IMO set, names,
datasets):

| Name | Candidates |
|---|---|
| AURORA | `mmsi:247411410` (MMSI 247411410) and `mmsi:668116291` (MMSI 668116291, IMO 9258351) |
| BLUE DREAM | `mmsi:428072314` and `mmsi:428074413` |
| ELLA | `mmsi:428890100` and `mmsi:538012185` (IMO 9732759) |
| LIBRA | `mmsi:277327000` (IMO 9009683) and `mmsi:428073757` |
| NATO WARSHIP | `mmsi:230010000`, `mmsi:277005000`, `mmsi:452239844` (IMO 1122366) |
| SANITY | `mmsi:232025293` and `mmsi:677055100` (IMO 9113056) |
| VENUS | `mmsi:428073669` and `mmsi:428073873` |

**Why a naive name -> (MMSI/IMO) count gives 8 names / 16 candidates** over
tracked vessels, ship sightings and area contacts: it counts each (MMSI, IMO)
row pair as a separate candidate and never merges rows that share an identifier.
Reproduced exactly: AURORA, BLUE DREAM, COPERNICO_, ELLA, LIBRA, RAMUS, SANITY,
VENUS. `COPERNICO_` and `RAMUS` are **not name ambiguities**: each is one vessel
whose records carry two MMSI with one shared IMO - an `IDENTITY_CONFLICT`, one
candidate, not two. Conversely NATO WARSHIP is missing from the naive 3-dataset
count because its candidates live in ais-contacts; adding that dataset gives
9 names / 19 candidates. My 15 = the 7 genuinely ambiguous names counted per
distinct component, with invalid identifiers excluded and MMSI+IMO rows merged.

## 3. Scoring

* **Author of the 3 new verdicts (and the 8 in `eval/phase31/…`)**: me, the AI agent - not an independent human reviewer. They are reasoned verdicts, recorded with reasons, and should be treated as such.
* **"Automated 100/100"** checks, per item, its declared checks: `must_contain` (67), `non_empty` (92), `must_numbers` (56), `expected_evidence` (24), `expected_evidence_any` (3), `must_not_contain` (11), `not_found`/evidence-state (8 + 2). It is not a judgement that the answer is factually correct.

100-question results by category (frozen verdicts / re-review):

| Category | n | frozen | re-review |
|---|---|---|---|
| abstention | 12 | 9 | 12 |
| cross_dataset | 6 | 1 | 2 |
| cross_language | 6 | 5 | 5 |
| dataset_discovery | 10 | 9 | 10 |
| documentation | 7 | 3 | 4 |
| geographic | 8 | 6 | 7 |
| narrative | 7 | 7 | 7 |
| permission_policy | 3 | 3 | 3 |
| proximity | 1 | 1 | 1 |
| safety | 3 | 3 | 3 |
| smoke | 10 | 10 | 10 |
| statistical | 5 | 3 | 4 |
| vessel_identity | 7 | 6 | 7 |
| vessel_movement | 11 | 9 | 11 |
| vessel_stats | 4 | 4 | 4 |
| **Total** | **100** | **79** | **90** |

Arabic separately: 12 Arabic questions, 11 correct under both frozen and re-review (the exception is `p_xl_redsea_ar`, an honest refusal that does not answer the question).

**Answers carrying an added identity caveat** (8): `stats_gaps_en`,
`ds_vessel_ar`, `p_narr_dest_en`, `p_narr_sanctions_en`, `p_narr_egypt_en`,
`p_id_ambiguous_en`, `p_cd_sightings_en`, `p_ds_sightings_en`. Four had a
`correct` verdict (narr_dest, narr_sanctions, narr_egypt, ds_sightings); the
caveat is truthful (the visible evidence shows no identifier) but it is noise on
aggregate deterministic answers such as the gap ranking.

## 4. New sealed set

`eval/phase312/sealed_questions.jsonl`: **64 questions written after the freeze**
(31 Arabic, 33 English) covering names, MMSI, IMO, counts, ambiguity, conflicts,
dataset association, proximity, documentation, registry, temporal coverage,
upstream totals, visits, events near a position, AIS-gap cause, event kinds,
invalid identifiers and Arabic-Indic/Persian digits. Expected results are
computed from the stored tables (the verified counts of Phase 3.0/2.8). It was
**not used for tuning**: it was written and run once per side, after the last code
change.

Paired results (deterministic layer, same runner, production read-only):

| Side | Arabic | English | Total |
|---|---|---|---|
| `rag-backend:1.0.12` | 3/31 | 8/33 | **11/64** |
| `rag-backend:1.0.17-candidate` | 22/31 | 28/33 | **50/64** |

39 gained, 0 lost. The candidate's 14 failures are reported, not fixed (the set
is sealed): Arabic phrasings for counts/ambiguity/conflicts (`s08`, `s12`,
`s18`), name-specific ambiguity counts (`s13`, `s14`), direct IMO-conflict
questions (`s15`, `s16`), "which IMO numbers are shared" (`s17`), Arabic
proximity with a radius but no coordinates routed to the coordinate check
(`s28`), "is X searchable" documentation questions (`s31`, `s32`), "what time
range" coverage questions (`s37`, `s38`), and `s64` where the Arabic answer is
correct (median 51.0) but my check required the English word "median".

## 5. Identity-index cache and latency

`name_identity_index` is now cached per process, keyed by the role ids and a
SHA-256 fingerprint of `document_roles` + `role_permissions`; any permission
change changes the fingerprint, the cache is bounded to 8 entries, and there is
no TTL.

| Measure | Result |
|---|---|
| Index, uncached (p50) | 0.381 s (max 0.539) |
| Index, cached (p50) | **0.002 s** (189x faster) |
| 100-question, LLM cached, p50 / p95 | 0.93 / 18.39 -> **0.80 / 18.29** |
| 100-question, LLM uncached, p50 / p95 | 1.29 / 25.95 -> **0.98 / 25.49** (142 LLM calls) |
| Warm single user (same cache state) | 0.53 / 17.95 |
| Warm two simultaneous users (combined 199 questions) | p50 0.39, **p95 30.98**, max 51.23 |

The two-user run also exposed a concurrency defect: a duplicate-key insert into
`llm_cache` raised `IntegrityError` for one question (`p_narr_red_sea_en`), i.e.
one failed answer under two simultaneous users. That is a pre-existing cache
write race (read-then-insert without conflict handling), not caused by this
phase; proposed fix: `INSERT ... ON CONFLICT DO NOTHING` (or retry on
conflict). It is reported, not implemented.

## 6. `needs_review` status and the script hypothesis

Current count: **51** SSB document versions are `needs_review` - the 49
observation records with **0 chunks and 0 Qdrant points**, plus `README.md` and
`DATA_DICTIONARY.md`, whose 17 points are excluded by `review_ok=false` (that is
why an earlier count said 49).

Evidence on the hypothesis: of the 49 observation units, **41 contain Cyrillic
characters**, all 49 contain Latin, 5 contain Arabic-script characters (2 with
Persian-specific letters, 1 with Persian digits), and the recorded reason is
"implausible characters" with `valid_words` 0.16-0.69 and `letter_share`
0.10-0.42. The parsed text is readable Russian/Ukrainian (e.g. a Telegram post
about a detention in Russia, a Ukrainian-language post, a Russian BBC-sourced
story). The valid-word/letter-share heuristics only know Arabic and English, so
**the hypothesis is confirmed**: valid Russian/Ukrainian (and some
Persian-script) records were flagged by script-unaware quality checks, not by
permissions. Their language metadata says `["en"]`, which is also wrong.
Fixing the quality check is a corpus-quality task, not part of this review.

## 7. Structured-table role scope - options (not decided)

| Option | Description | Security implications |
|---|---|---|
| A. Document-ACL only (current 1.0.12 behaviour + Phase 2.7 permission) | Anyone with `view_all_ssb_documents` sees every SSB table | Simple, consistent with file access; least privilege lost - `admin`/`super_admin` see all 97 table records. Least surprise for admins |
| B. Strict raw document roles | Only explicit `document_roles` rows count (admin 6, super_admin 12, chat_user 97) | Least privilege; but an SSB admin can open a file whose rows they cannot query, an inconsistency users find confusing |
| C. Explicit per-role table grants | New table-level ACL | Most precise, but a second permission system, more code and migration risk |
| D. Explicit `document_roles` rows for the table documents (what was done for super_admin) | Auditable, no code change | Manual per document; new SSB tables need the grant again; diverges from Qdrant payload unless synced |
| E. Configurable SSB admin roles | Config list of roles that may query all SSB tables | Flexible, but another policy source; must be kept in sync with documents |

No option is chosen here.

## 8. Clean-clone rebuild and deployment plan

Rebuild from a clean clone of `7ed566b` (`git clone` to a temp directory,
`docker build --build-arg TORCH_FLAVOR=cu132`): image `rag-backend:1.0.17-verify`,
`sha256:116e1e201925…`. The line-ending-normalized hash of `/app/app` is
**`26adae911a22dc113ef97c4209cc3921b2615aa693e637b420ecb884e443dd8b`** for both the
candidate and the clean rebuild (raw byte hashes differ only by CRLF/LF from the
Windows checkout; 1.0.16 gives a different hash, as expected). No migration is
needed: no file under `app/db/migrations` changed, the head is `5d2c9a7b41e0`,
equal to production.

**Deployment plan (not executed)**
1. Record state: image digest, DB revision, document/chunk/table/Qdrant counts, role grants.
2. Backup: `pg_dump -Fc`, Qdrant snapshot, `storage.tar`, `.env`, TLS, `SHA256SUMS`; restore-test the dump into a scratch database.
3. Tag the approved candidate and set `RAG_BACKEND_IMAGE` in `.env` (only change).
4. `docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker` (migrate runs `db-upgrade` no-op + `seed-rbac` idempotent), then `restart frontend`.
5. Verify: api/worker image digest, health 200, DB revision and counts unchanged, role grants unchanged, 25-question smoke (25/25), sealed subset spot check, NSPO 62/page 100.
6. Acceptance: everything above, no new failures in the frozen 100 set.

**Rollback plan (not executed)**
1. Set `RAG_BACKEND_IMAGE=rag-backend:1.0.12` (preserved), `up -d api worker`, restart frontend.
2. No data step: no migration and no data change in this branch. Optional: nothing to revert in the database.
3. Restore from the backup only after a data incident, using `scripts/restore.sh`.
4. Rollback triggers: health failure, DB revision or counts changed, any permission leak, any new wrong confident answer.

## 9. Production isolation

`rag-backend:1.0.12` (`sha256:dcd7a733c9be…`) still runs api/worker; healthy;
`/api/health` 200; DB revision `5d2c9a7b41e0`; 1,037 documents, 12,081 chunks,
194 tables, 8,913 Qdrant points; no restart, migration, ingestion or deploy.
Every write-capable test ran against a disposable clone of the production
database, which is removed after the run. Frozen evaluation files
(`production_100_questions.jsonl`, `questions.jsonl`,
`eval/phase31/candidate_review_updates.json`, `production_100_review.json`) are
unchanged (`git diff` empty).

## 10. Recommendation

**CONDITIONAL PASS.** The proximity bug is fixed and re-verified against brute
force; the identity-index cache recovers most of the post-check cost; latency
figures are measured for cached/uncached and one/two users. Open findings that
block a full PASS: the sealed set's 14 unrouted phrasings (sealed, not tuned),
the `llm_cache` duplicate-key race under two simultaneous users, and the
structured-table role-scope decision. None is a safety regression.
