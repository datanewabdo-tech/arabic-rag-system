# SSB Phase 2.1 - ingestion readiness

Independent assessment of whether the system is ready for full SSB ingestion.
It is **not** permission to start it: no full ingestion is authorized here.

Evidence sources: the audit run of the 22 public SSB questions (22/22), the
source-data recomputation (`SSB_PHASE21_DATA_ACCURACY_AUDIT.md`), the permission
probes, the full test suite, and the preserved regression results.

## 1. Criteria

| # | Criterion | Status | Evidence / gap |
|---|---|---|---|
| 1 | Dataset discovery | **PASS** | `ds_vessel_en`, `ds_ar`, `doc_datasets_en` pass; registry-based inventory (`dataset_inventory`) |
| 2 | Dataset completeness | **PARTIAL** | the inventory lists every ingested family, but kinds present in the sample and not ingested (gps, flight, thermal, ...) are only implied by a note - the manifest is not ingested as structured inventory |
| 3 | Movement-history routing | **PASS** | 3/3 movement items plus variants (`where was`, positions, relative period, Arabic) |
| 4 | Vessel identity resolution | **PASS** | MMSI/IMO/name; ambiguous names ask (`ambiguous_vessel_en`); `resolve_vessel` tests |
| 5 | AIS statistical accuracy | **PASS** | every recomputed value matches; one wording ambiguity: "Distinct MMSI: 22" is the fixes universe, the vessel table has 23 |
| 6 | Geographic calculations | **PASS** | radius, bbox, haversine, coordinate validation, invalid input, boundary limitation |
| 7 | Time-aware proximity | **PASS** | requires time window AND distance; labelled possible association |
| 8 | Cross-dataset associations | **PARTIAL** | exact `vessel_key`/MMSI joins with time-window counts; name-based joins (sightings/news) are not implemented |
| 9 | Arabic/English functionality | **PARTIAL** | 2 Arabic items pass with Arabic answers; broader Arabic coverage is not measured |
| 10 | Evidence citations and provenance | **PARTIAL** | every record answer cites `[n]` + dataset; the dataset-inventory answer cites a synthetic "SSB knowledge base" label, not an actual record |
| 11 | Abstention and uncertainty | **PASS** | unknown MMSI, sparse month, invalid coordinates, undocumented boundary; abstention set 12/12 |
| 12 | Permissions | **PASS** | live probes: chat_user sees, no roles/unknown role see nothing, needs_review excluded |
| 13 | Authenticated concurrency isolation | **NOT TESTED** | no credentials and no isolated environment; code analysis only (see security audit) |
| 14 | `needs_review` handling | **PASS** | 51 versions classified, nothing re-processed automatically; recommendations below |
| 15 | Existing-corpus regression | **PASS** | 24-set 22/24 (baseline 21/24), abstention 12/12, completeness 12/13 |
| 16 | Full test-suite health | **PASS** | 417 passed, 51 skipped, 1 failed - the pre-existing parsing/corpus failure, confirmed not SSB-related |
| 17 | Sealed evaluation readiness | **NOT TESTED** | procedure and safeguards documented; not authorized to execute |
| 18 | Backup and rollback readiness | **PASS** | verified backups (7/7 checksums) and source-scoped rollback docs |
| 19 | Production-image readiness | **PARTIAL** | code at `e9e6b0f` is complete and tested; the running `rag-backend:1.0.7` image (`394d560cd810`) does **not** contain the SSB code (`/app/app/ssb` absent, no corpus filter). No migrations are needed; deployment requires a rebuild and `DEPLOY` |

Counts: 10 PASS, 6 PARTIAL, 3 NOT TESTED, 0 FAIL.

## 2. Overall classification

**CONDITIONALLY READY - REQUIRED CORRECTIONS REMAIN.**

The integration is functional and evidenced (22/22 public SSB items, no
existing-source regression, verified permissions, independently checked
numbers), but it is not unconditionally ready:

Required before relying on it for full ingestion:

1. **Vessel-identity labelling** - say which universe each MMSI count refers
   to ("22 with AIS fixes" vs "23 in the vessel table") and check the labels.
2. **Dataset inventory provenance** - identify the actual source of the
   inventory instead of a synthetic citation, and make not-ingested kinds
   explicit (e.g., ingest the manifest as structured inventory).
3. **Cross-dataset joins** - implement at least one name-based association that
   is clearly labelled possible, or formally accept exact-identifier-only.
4. **Authenticated concurrency test** - in an isolated environment or with a
   temporary authorized test user.
5. **Sealed final evaluation** - only as the last independent comparison, with
   the documented safeguards.
6. **Image build and deployment** - rebuild from `e9e6b0f` (or later) and deploy
   with `DEPLOY`; no migration is required.

These are corrections to evidence and coverage, not signs of a broken
integration. The alternative classification "READY FOR FULL INGESTION REVIEW"
is not justified while the concurrency criterion has no test and the running
image lacks the code.

## 3. `needs_review` recommendations

51 versions (49 records + 2 documentation files), 55 units:

| Category | Units | Assessment | Recommendation |
|---|---|---|---|
| Cyrillic text (Russian/Ukrainian) | 41 | false positive of the old checker; the current logic accepts them | re-process after authorization (no data change until then) |
| Markdown code spans | 6 | false positive (identifiers, not broken font mapping) | re-process after authorization |
| Short Arabic headlines with no "ال" | 4 | plausibly valid; accepted only because the mixed header changes the article calibration | human review, or a headline-aware rule |
| Hebrew Telegram posts | 3 | correctly rejected (unsupported script) | human decision on Hebrew support |
| Reversed Arabic words | 1 | genuine corruption signal | needs re-extraction or manual review |

No record was re-processed or ingested during this audit.

## 4. Backup and rollback

* `D:\backups\ssb-pilot-20261216-120846` - 220 MB, 7/7 files OK against its
  `SHA256SUMS`, Qdrant snapshot mapped to `chunks_bge-m3_v1` with the alias
  mapping recorded.
* `data\backups\20261216-105109` - the pre-1.0.7 deployment backup (verified in
  the deployment phase).
* SSB records are distinguishable by `document_key LIKE 'ssb:%'` and
  `corpus=ssb`; rollback is documented in `docs/SSB_ROLLBACK.md` and
  `docs/SSB_PHASE2_ROLLBACK.md` and never touches non-SSB data.
* Missing evidence: none for the pilot; a fresh backup must be taken immediately
  before the full ingestion.
