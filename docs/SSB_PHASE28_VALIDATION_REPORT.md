# SSB Phase 2.8 - validation report

Date: 2026-12-17. Everything ran read-only against the production data with
`rag-backend:1.0.12` as the runtime; no production row, payload, permission or
image was changed.

## A. Executive summary

Deterministic vessel and identifier inventory **is working** for the ingested,
accessible SSB corpus. Inventory questions now route to a deterministic engine
that examines all 8 structured datasets, validates MMSI/IMO, separates
confirmed identities from name-only mentions and conflicts, reports provenance
for every record and paginates explicitly. 36/36 inventory questions pass for
`chat_user`, `admin` and `super_admin` (byte-identical answers); `ssb` and
`auditor` get no data. The existing 456 unit tests (411 baseline + 45 new) pass,
and the deterministic layer of the 25- and 100-question sets is unchanged.

## B. Inventory results (as `chat_user`, the same for `admin`/`super_admin`)

| Measure | Value |
|---|---|
| Records examined | 15,640 in 8 structured datasets (5,671 map-event rows without vessel fields) |
| Distinct observed vessel names | **782** attached to identities + **251** name-only = **1,033** |
| Valid distinct MMSI | **816** |
| Invalid MMSI values | **2** (`42738630`, `62956631`) |
| Valid distinct IMO | **412** |
| Invalid IMO values | **15** |
| Confirmed unique vessels (identifier components, no conflict) | **808** |
| Identity conflicts | **4** components |
| Possible matches | name-only rows whose name matches an identity (0 in this corpus; ambiguous names: 7) |
| Name-only mentions | **463 records / 251 names** |
| Unresolved observations | **0** |
| Identities in more than one dataset | **82** |

These are separate categories, never one vessel total. Confirmed identities
are identifier-backed candidates, not legal vessel identities.

## C. Dataset coverage

All 8 ingested structured datasets were examined (see
`SSB_PHASE28_DATASET_COVERAGE.md`). Not examined because they are not ingested:
area sweeps, drone, flight, GNSS cells, GNSS events, market, ship positions,
thermal, place cache, eez-enter events, downsampled tracks. Upstream totals are
unknown for most entries and are never substituted.

## D. Test results

| Test | Result |
|---|---|
| Unit tests (`test_ssb_inventory.py`) | **45 passed**: MMSI/IMO/name normalization, check digit, leading zeros, nulls, invalid values kept, Arabic/English names, duplicates, conflicts, name ambiguity, invalid IMO never joins, pagination, Arabic/English rendering, 20 routing cases, 10 non-inventory questions not stolen, unauthorized role, exports |
| Backend suite | **456 passed, 52 skipped** (Postgres/Qdrant integration tests in the test container), 0 failed |
| Integration evaluation (36 questions, `chat_user`) | **36/36** |
| Same evaluation, `admin` | **36/36**, answers identical to `chat_user` |
| Same evaluation, `super_admin` | **36/36**, answers identical to `chat_user` |
| Same evaluation, `ssb` | 0/36 - every answer is the no-access message (or its Arabic form) |
| Same evaluation, `auditor` | 0/36 - same no-access message |
| Arabic-English equivalence | Arabic questions return the same counts as English (782, 816/2, 412/15, 808/4/463) |
| Deterministic regression, 25-question set | compute() output **unchanged** vs 1.0.12 |
| Deterministic regression, 100-question set | compute() output **unchanged** vs 1.0.12 |

The 25- and 100-question full evaluations were not re-run through the LLM
because that writes cache/conversation rows to the production database, which
this phase forbids. Their deterministic layer is unchanged; the 1.0.12
production baseline remains 25/25 and 79/100.

## E. Performance

Cold full scan 0.54 s; a full inventory answer 0.96-1.51 s; evaluation p50
0.92 s / p95 1.42 s. No new storage was needed.

## F. Known limitations

* 49 SSB documents are `needs_review` with no searchable chunks.
* Document mentions are not extracted into identity; only structured records
  and preserved identifiers count.
* No production account holds the `admin` role (the `admin` username is
  `super_admin`); the `admin` role was exercised through its real role row.
* `ssb` has no SSB grants by design; the structured table grant difference is
  unchanged and out of scope.
* The evaluation set covers the deterministic layer, not LLM phrasing.

## G. Deployment status

**Implemented and tested locally.** A candidate image is built only after this
validation (`rag-backend:1.0.13-candidate`, not deployed). Production remains
`rag-backend:1.0.12`. Deployment waits for explicit approval.
