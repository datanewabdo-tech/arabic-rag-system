# Phase 3.1.1 - adversarial identity conflict tests

## 1. Real conflicts used

The four IMO values found with two MMSI each in the ingested SSB tables:

| IMO | MMSI A | MMSI B |
|---|---|---|
| 9046083 | 341596002 | 511100295 |
| 9175078 | 613004200 | 667002253 |
| 9247431 | 613447808 | 631010161 |
| 9318400 | 620800767 | 677056900 |

## 2. Behaviour under test (`backend/tests/test_phase311_identity.py`)

| Test | Expected | Result |
|---|---|---|
| Each real conflicting IMO | one component, status `IDENTITY_CONFLICT`, both MMSI and the IMO preserved, no `CONFIRMED` | pass (4 cases) |
| Valid checksum does not confirm assignment (9162643 on two hulls) | conflict | pass |
| Exact MMSI with two different IMO | conflict, both IMO kept | pass |
| Same name on several identities | 2 identities, ambiguous name index, sighting = POSSIBLE_MATCH with `ambiguous_name`, no identity id | pass |
| Name-only report mention | POSSIBLE_MATCH or NAME_ONLY, never attached | pass |
| Short MMSI (8 and 5 digits) | kept invalid with reason, never joins | pass |
| Invalid IMO check digit | kept invalid, never joins | pass |
| Arabic-Indic MMSI / Persian IMO | normalized correctly | pass |
| Missing identifiers | unresolved, no identity | pass |
| Vessel absent from the datasets | no identity | pass |

Critical rule enforced: a valid IMO checksum proves format only. Rows with the
same IMO and different MMSI become `IDENTITY CONFLICT - DO NOT MERGE` (rendered
as `IDENTITY_CONFLICT` with every side listed); the system never picks the most
common or newest MMSI.

## 3. Live reconciliation (production tables, read-only)

* 812 identity components = 808 confirmed + 4 conflicts.
* 7 names shared by several identities (`aurora`, `libra`, `ramus`, `venus`,
  `sanity`, `blue dream`, `nato warship`) - the last has 3 candidate identities.
* 2 invalid MMSI (8 digits), 15 invalid IMO (bad check digit or wrong length).

## 4. Remaining limitations

The conflict is detected when a row carries both values. A conflict split
across two rows with no shared value (MMSI A + IMO X in one row, MMSI B + IMO X
in another) is detected because the IMO is shared; a conflict where each row has
a different MMSI **and** a different IMO cannot be linked and stays two
identities (correctly, no evidence of a relation).
