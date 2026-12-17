# SSB Phase 2.8 - final security, identity and regression verification

Date: 2026-12-17. Verification-only. Production stayed on `rag-backend:1.0.12`
(`sha256:dcd7a733c9be…`) and was not modified; the candidate was never deployed.

## 1. Executive decision

**CONDITIONAL PASS.**

The identity, counting, Arabic/English, regression and image checks pass. One
permission-scope defect blocks deployment as-is: the inventory reads
structured tables that the existing application does not authorize for
`admin`/`super_admin` (section 2). No unauthorized role gains data, and no
count is wrong for the data that is read, but least privilege is violated.
Deploy only after the scope is decided (fix the loader, or explicitly authorize
broadening the structured-table grants).

## 2. Permission verification by role

Actual permission-resolution code (`load_ssb_tables` = the existing
application path; `load_source_rows` = the inventory path), live database:

| Role | Existing app: tables (rows) | Inventory: datasets (rows) | Inventory exports | Leak to role? |
|---|---|---|---|---|
| `chat_user` | fixes, vessels, events, sightings (9,112) | 8 datasets (15,640 source rows) | 818 MMSI / 812 identities | existing access |
| `admin` | **sightings only (462)** | **8 datasets (15,640)** | **818 / 812** | **over-broad** |
| `super_admin` | **sightings only (462)** | **8 datasets (15,640)** | **818 / 812** | **over-broad** |
| `ssb` | none | none | 0 / 0 | no |
| `auditor` | none | none | 0 / 0 | no |

Root cause: `load_source_rows` calls `ssb_role_ids()` (the Phase 2.7
document-level permission `view_all_ssb_documents`) before filtering by
`document_roles`. The existing application path (`load_ssb_tables`,
`permitted_tables`) uses the caller's raw roles. There is no separate
table-level ACL: a `TableRecord` is protected by its document's
`document_roles`, so expanding the role set effectively broadens the
structured-table access.

Measured impact of the proposed one-line correction (identity function in
place of `ssb_role_ids`, run in memory without changing the source): `admin`
and `super_admin` would inventory only `map-events` and `ship-sightings`
(6,133 rows, 0 identities, 462 name-only), because those are the table
documents they are granted. `chat_user` keeps the full 8-dataset inventory;
`ssb` keeps none.

Pagination totals, exports, counts and provenance follow the same loader, so
they disclose exactly what the loader discloses. For `ssb`/`auditor` all are
empty (no rows, no totals, no export rows). For `admin`/`super_admin` they
currently disclose data from non-granted tables - the defect.

No new permission was created or granted during verification.

## 3. Source-key identity semantics

| Key source | Accepted format | Actual data |
|---|---|---|
| `fixes.vessel_key`, `vessel-events.vessel_key`, `tracked-vessels.key` | `mmsi:<digits>` or `imo:<digits>` (`parse_vessel_key`) | 8,649 rows with `mmsi:` keys, all 9-digit valid |
| `imo:`-prefixed keys | accepted | 0 rows |
| malformed | rejected (`name:VIRUSST`, 1 row) | the row stays as a name-only observation |
| empty / null | ignored | 6,990 rows (map events, sightings, ...) |
| key with invalid identifier | normalized; invalid values never join | 0 rows in the data; unit-tested (`mmsi:12345`) |
| key disagreeing with the row's MMSI/IMO | row value wins today, key ignored silently | 0 rows in the data |
| duplicate keys | one identity, several observations | no duplicated tracked-vessel ids (24 ids) |

No conflicting or duplicate key was silently merged. Hardening proposed for
the key/row disagreement case (currently untested by data): add a
`key_mismatch` flag instead of silently preferring the row value.

## 4. Reconciled inventory totals

Independently recalculated from the stored tables
(`production_independent_checks.py`, `tmp_phase28_identity.py`) and compared
with the inventory:

| Claim | Independent value | Verified |
|---|---|---|
| 15,640 examined rows | 8250+24+376+462+38+758+61+5671 | yes |
| 1,033 normalized names | 782 identity names + 251 name-only | yes |
| 782 names attached to identities | `name_index` | yes |
| 251 name-only names | 463 name-only rows | yes |
| 816 valid / 2 invalid MMSI | 818 distinct, 2 are 8-digit | yes |
| 412 valid / 15 invalid IMO | 427 distinct, 15 fail | yes |
| 808 confirmed components | 812 components - 4 conflicts | yes |
| 4 identity conflicts | components with 2 MMSI | yes |
| 463 name-only records | 462 sightings + 1 tracked vessel | yes |
| 82 identities in several datasets | 84 MMSI in >= 2 datasets, minus 2 extra MMSI inside 2 multi-dataset conflict components | yes |

The 808 confirmed and 4 conflict components are disjoint parts of 812
components: 808 have one MMSI (and at most one IMO); 4 have two MMSI sharing
one IMO. No component lacks an MMSI.

Shared catalogue entries do not load physical tables twice: loading iterates
`TableRecord` rows (8 table documents -> 8 datasets), not the 55 catalogue
entries; `ship_sightings/discovered` and `fleet` are one 462-row table, read
once. Map events are counted in the 15,640 examined rows and never as
identities (5,671 rows without vessel fields). Invalid identifiers are
retained on their observations and never create identity nodes (unit test
`test_invalid_imo_never_joins_two_vessels`); 15 invalid-IMO rows still join
through their valid MMSI, and the invalid value is only a flag. The leading
zero limitation is documented (MMSI stored as BIGINT; the two 8-digit values
may have lost a leading zero and are not repaired).

## 5. Vessel-profile tests (actual data)

MSC LEA II (`mmsi:636018325`):

| Fact | Value | Source |
|---|---|---|
| MMSI / IMO | 636018325 / 9162643 | tracked-vessels + fixes |
| Current observation | position_at 2026-12-15 06:54:57, 38.45506, 15.69577, destination ITGIT, origin El Dekheila, ETA 2026-12-12 22:00 | tracked-vessels.csv |
| Latest AIS fix | 2026-12-15 06:54:57, 38.45506, 15.69577 | fixes.csv |
| Historical destinations | ITGIT, EGEDK (two events on 2026-12-08 09:09:55.394/.415 - near-simultaneous, so no ordering between them is claimed) | events.csv |
| Newest-record check | tracked-vessels record (12-15) is newer than every destination event -> latest destination ITGIT | computed |
| Events | 19 (ais_gap 9, risk_alert 4, eta_changed 3, dest_changed 2, position_jump 1), chronological | events.csv |
| AIS history | 4869 fixes, 2026-12-02 18:07 -> 2026-12-15 06:54, 1921.665 km | fixes.csv |
| Datasets | fixes, tracked-vessels, vessel-events | inventory |
| Unrelated fixes / events | 0 / 0 | filtered by exact identifier |

Other cases:

| Case | Result |
|---|---|
| Several datasets | JW KANCHANA `636026995`: area-contacts, fixes, tracked-vessels, vessel-events |
| Multiple historical destinations | ZIM EMERALD `563291900`: 5 dest_changed events, 5 distinct destinations |
| Conflicting identifiers | `mmsi:341596002` + `mmsi:511100295`, IMO 9046083, name COPERNICO_, 2 observations, status IDENTITY_CONFLICT |
| Ambiguous name | `aurora` -> 2 candidate identities (also `nato warship` -> 3); never presented as one identity |
| Name-only sighting | `JS Ukushima`: NAME_ONLY_MENTION, identity_id null |

## 6. Arabic and English routing

The 36-question inventory set has 27 English and 9 Arabic questions across all
groups except coverage. Results: 36/36 for `chat_user`, `admin` and
`super_admin`, with **byte-identical answers** between the three roles;
`ssb` and `auditor` 0/36 with only the no-access message (Arabic for Arabic
questions). Arabic and English questions return the same counts (782 names,
816/2 MMSI, 412/15 IMO, 808/4/463 identities).

## 7. 25-question and 100-question regression

Run on an isolated clone of the production database (restored from
`D:\backups\deploy-1.0.11-20261217-122902` into a temporary Postgres container,
seeded with the candidate; production database untouched), with the candidate
image and the real Qdrant/LLM/storage read-only.

| Set | Candidate on clone | 1.0.12 baseline | Comparison |
|---|---|---|---|
| 25 public SSB questions | 25/25 | 25/25 | identical |
| 100 production questions | 79/100 (58 auto pass, 20/18 manual) | 79/100 | **per-item pass/fail set identical**, same 7 failing items, same check outcomes |

No regression was hidden by the aggregate: every item's pass/fail and every
check name/outcome was compared with the 1.0.12 run.

Routing classes explicitly checked (no inventory capture): movement history,
latest position, destination history, vessel events, distance/proximity,
geographic, AIS gap, vessel statistics and dataset discovery - covered by the
25/100 items of those classes (all unchanged) and the unit test
`test_non_inventory_questions_are_not_stolen` (10 phrasings).

## 8. NSPO regression

On the clone with the candidate: `route=fact`, "NSPO owns approximately 62
companies [1]", cited to `1egyea2025001-source-pdf-1-100.pdf` page 100 - same
as production.

## 9. Candidate image

| Item | Value |
|---|---|
| Tag | `rag-backend:1.0.13-candidate` |
| Digest (image ID / repo digest) | `sha256:a2ea8cdf6f99796c34b407a8b7b34e37197d150623f72367f15faae135ad245f` |
| Created | 2026-12-17T12:29:01Z |
| Source commit | `f8bc4c2` (`fix/phased-final-readiness`) |
| Python / key deps | 3.12.15; torch 2.15.0+cu132; fastapi 0.163.2; sqlalchemy 2.1.9; pydantic 2.14.4; duckdb 2.0.1 |
| Inventory module | `/app/app/ssb/inventory.py` present |
| Migration status | repository head `5d2c9a7b41e0` = clone revision; `db-upgrade` no-op |
| Startup / health | API container from the image against the clone: healthy, `/api/health` 200 `{"status":"ok","database":"ok"}` |
| Targeted tests | 78 passed in the image (inventory/SSB/permissions files); 104 passed against the clone Postgres (API + permission + SSB tests, including the SSB-admin file test) |
| Sample/test data | none (no `app/ssb/sample`, tests excluded by `.dockerignore`) |
| Reproducibility | normalized file hashes inside the image equal the commit blobs (`inventory.py 18f64b74…`, `query.py 80d5faf5…`, `settings.py abb6136d…`); Docker builds are not bit-for-bit reproducible, but the content matches the reviewed source |

## 10. Remaining limitations

* 49 SSB documents are `needs_review` with no searchable chunks.
* Names from the source are noisy (`@(@@@EDA;SKU&;*D2^0`) and 2 MMSI / 15 IMO values are invalid; reported, not repaired.
* MMSI/IMO are stored as BIGINT, so original formatting (leading zeros) is already lost.
* Document text mentions are not part of identity.
* No production account holds the `admin` role; the `admin` role row was used.
* The 36-question set exercises the deterministic layer; the LLM only phrases it.
* The full 25/100 evaluations ran against a database clone (the only compliant way); production Qdrant/LLM/storage were read-only.

## 11. Defects and proposed minimal corrections

| Sev. | Defect | Proposed correction |
|---|---|---|
| **High** | Inventory structured-table access for `admin`/`super_admin` exceeds the existing application permission (8 datasets vs 1) | Remove `roles = ssb_role_ids(...)` from `load_source_rows` so it matches `load_ssb_tables`; or, if the client wants admins to have all SSB tables, authorize a separate structured-table grant change (not part of this phase) |
| Medium | Key/row disagreement would be silently dropped (no data today) | Add a `key_mismatch` flag and keep both values as evidence |
| Low | Malformed `name:VIRUSST` key is ignored (the name is still kept as name-only) | Record rejected keys with a reason in the observation flags |
| Low | Test insertion bug: the new API test split `test_documents_lifecycle` | Fixed during verification (test-only; the candidate image excludes tests) |

## 12. Rollback readiness

`rag-backend:1.0.12` is preserved and production still runs it. The candidate
adds no migration, table, Qdrant payload, permission or model change, so a
rollback is an image swap only (`docs/SSB_PHASE28_ROLLBACK.md`). The latest
full data backup is `D:\backups\deploy-1.0.11-20261217-122902` with SHA256SUMS.
No data restore is needed for a code rollback.

## 13. Reproduce

```powershell
# unit + integration
docker run --rm -v "D:\arabic-rag-system:/work:ro" rag-backend:1.0.12 sh -c "uv pip install --python /app/.venv/bin/python pytest==9.2.0 pytest-asyncio==1.5.0 && cd /work/backend && PYTHONPATH=/work/backend /app/.venv/bin/python -m pytest tests -q"
# permission matrix (read-only, live DB)
docker run --rm --network rag-prod_internal --env-file <clean-env> -v "D:\arabic-rag-system:/work" -v "D:\arabic-rag-system\data\storage:/data/storage:ro" -e POSTGRES_HOST=postgres -e QDRANT_URL=http://qdrant:6333 -e STORAGE_ROOT=/data/storage -w /work rag-backend:1.0.12 sh -c "PYTHONPATH=/work/backend python /work/tmp_phase28_perm_verify.py"
# inventory evaluation, per role
docker run --rm --network rag-prod_internal --env-file <clean-env> -v "D:\arabic-rag-system:/work" -v "D:\arabic-rag-system\data\storage:/data/storage:ro" -e POSTGRES_HOST=postgres -e QDRANT_URL=http://qdrant:6333 -e STORAGE_ROOT=/data/storage -w /work/eval/ssb rag-backend:1.0.12 sh -c "PYTHONPATH=/work/backend:/work/eval/ssb python /work/eval/ssb/run_inventory_eval.py --role <role> --label inventory_<role>"
# 25/100 on an isolated clone
docker run -d --name rag-verify-pg --network rag-prod_internal -e POSTGRES_PASSWORD=verifypass -e POSTGRES_USER=rag -e POSTGRES_DB=rag postgres:16.16-bookworm
docker run --rm --network rag-prod_internal -v "D:\backups\deploy-1.0.11-20261217-122902\postgres.dump:/d.dump:ro" -e PGPASSWORD=verifypass postgres:16.16-bookworm sh -c "pg_restore -h rag-verify-pg -U rag -d rag --no-owner --no-privileges /d.dump"
# then run run_ssb_eval.py / run_production_100.py with POSTGRES_HOST=rag-verify-pg
```

The one-off verification scripts referenced above remain as scratch files in
the workspace root (`tmp_phase28_*.py`, preserved, not committed, following the
repository's `tmp_` convention); they are read-only.
