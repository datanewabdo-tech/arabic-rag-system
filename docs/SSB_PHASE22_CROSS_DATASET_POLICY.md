# SSB Phase 2.2 - cross-dataset association policy

Status: **Implemented** (name-based associations, clearly labelled) and
**Tested** (unit); the exact-identifier path is verified live.

## 1. Association levels

| Level | Basis | Presentation |
|---|---|---|
| Exact identifier match | same `vessel_key` or MMSI in both records | "matched by the exact identifier" - the only confirmed link |
| Verified identity | authoritative source states the identity (e.g. vessel record with both MMSI and IMO) | used for vessel resolution, never inferred from a name |
| Possible name-based association | a ship-sighting name contains the vessel's name | "Possible name-based associations (NOT identity)" with method and confidence |
| Time-window association | AIS fixes around a record's timestamp | count only, labelled "time-window association only" |
| Unresolved / ambiguous | several vessels match a name | the system asks; nothing is associated |

## 2. Implementation

* `app/ssb/query.py::name_associations(vessel, sightings, fixes, window_hours=6)`
  returns, for every sighting whose `ship` contains the vessel name:
  the sighting's own `id`, `ship`, `place`, `posted_at` timestamp, the
  `method` ("name substring"), `confidence` ("possible") and the number of AIS
  fixes inside +/-6 h.
* The cross-dataset answer
  (`Which events can be associated with <vessel>?`) keeps the exact-identifier
  event join first, then reports name-based associations and the unmatched
  records.
* Every record keeps its SSB id and its timestamp; both source records are
  named in the answer.

## 3. Rules honoured

1. A name never establishes identity: the output says "NOT identity" and
   `confidence: possible`.
2. Time and distance are supporting evidence only: the count is labelled a
   time-window association, never a link.
3. Ambiguous matches are presented as candidates (the vessel resolver asks).
4. No relationship is fabricated: only rows present in the sighting table are
   listed.
5. Exact-identifier behaviour is unchanged (same code path, same wording).
6. IMO is not used for sightings (they have no IMO field); the join uses the
   vessel name only for that dataset.

## 4. Tests

* `backend/tests/test_ssb_query.py::test_name_associations_are_possible_not_identity`
  - a matching sighting is returned with `possible`/`name substring` and a
    time-window count, a non-matching sighting is not, and one fix inside the
    window is counted while a fix a day later is not.
* Evaluation item `cross_events_en` (`Which events can be associated with MSC
  LEA II?`) - exact-identifier path, passes.

## 5. Why no general graph

A broader "graph intelligence" layer (multi-hop joins, fuzzy names, geographic
matching as evidence) would risk presenting coincidences as relationships. The
policy is deliberately narrow: exact identifiers are confirmed; names and
time windows are labelled leads. Expanding it should be a separate phase with
its own evaluation.
