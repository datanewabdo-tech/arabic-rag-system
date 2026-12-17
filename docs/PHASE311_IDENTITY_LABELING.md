# Phase 3.1.1 - identity labelling

## 1. Demonstrated defect

`p_cd_sightings_en` ("Which ship sightings mention MSC LEA II?") returned a
document list that presented name mentions as if they identified the vessel,
without a NOT-identity warning.

## 2. Implementation

`app/ssb/query.py`:

* New deterministic branch `_SIGHTING_NAME_Q` -> `_sighting_name_answer`.
  It runs the existing `name_associations(vessel, sightings, fixes)` over the
  ship-sightings table and renders:
  - `NAME-ONLY LEAD — NOT IDENTITY` (EN) / `مؤشر قائم على تطابق الاسم فقط — لا يثبت الهوية` (AR),
  - the matched name, the number of sightings,
  - per sighting: ship, place, timestamp, record id, AIS fixes within +/-6 h,
    method and confidence,
  - "the time-window count is a possible association only, never a confirmed link".
* The answer state is `relationship_unestablished`.
* When no vessel resolves but the question names a sighting ship, the same
  renderer is used with the sighting name (still no identity).
* The branch never assigns `identity_id` to a sighting and never merges vessels
  by name.

The three evidence categories are used consistently: `CONFIRMED IDENTIFIER LINK`
(identity components with valid MMSI/IMO), `POSSIBLE ASSOCIATION - NOT
CONFIRMED` (time-window or proximity counts), `NAME-ONLY LEAD - NOT IDENTITY`
(sighting/report/narrative name matches).

## 3. Result

| Question | Baseline | Candidate |
|---|---|---|
| p_cd_sightings_en | document list, no warning (auto FAIL) | `NAME-ONLY LEAD — NOT IDENTITY: 0 ship sightings mention "MSC LEA II"…` (auto PASS) |

The count is 0 because the ship-sightings table contains naval sightings, not
MSC LEA II; the answer says so instead of implying identity.

## 4. Tests

* `test_same_name_on_several_identities_is_not_merged`
  (`test_phase311_identity.py`).
* `test_name_only_report_mention_is_not_identity`.
* Four real conflicting IMO values never merge.
* The existing `name_associations` test stays green.

## 5. Remaining limitation

The generic document/metadata route can still mention a vessel name without a
NOT-identity label when it is not routed to this branch (e.g., a question that
names a document rather than a sighting). The deterministic branch covers
sighting questions; a general post-check on name-only answers is still open.
