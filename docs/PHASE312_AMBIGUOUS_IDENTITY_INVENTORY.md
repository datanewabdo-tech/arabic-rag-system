# Phase 3.1.2E - ambiguous identity inventory

## 1. Defect

`p_id_ambiguous_en` ("Which vessel records are ambiguous?") was counted as an
automated pass while returning only tracked-vessels aggregate counts - it did
not identify a single ambiguous record.

## 2. Implementation

`_AMBIGUOUS_Q` + `_ambiguous_inventory` in `app/ssb/query.py`, answered from
the deterministic SSB inventory (`app/ssb/inventory.py`):

* every name attached to more than one identity component;
* candidate count and, per candidate, the inventory id, valid MMSI/IMO and the
  datasets that carry it;
* explicit statement that a name alone cannot identify a unique vessel;
* every candidate is listed - the most common, newest or apparently plausible
  one is never selected;
* answer state `conflicting_identity`; if no SSB records are accessible, the
  no-access message with `not_permitted`.

## 3. Verified inventory (production data)

| Name | Candidates |
|---|---|
| aurora | 2 (`mmsi:247411410`, `mmsi:668116291`) |
| blue dream | 2 |
| ella | 2 |
| libra | 2 |
| nato warship | **3** (`mmsi:230010000`, `mmsi:277005000`, `mmsi:452239844`) |
| sanity | 2 |
| venus | 2 |

Seven names, 15 candidate identities in total. These are exactly the names
where one string maps to several identifier components; the candidates are not
invented.

## 4. Tests

* 100-question item `p_id_ambiguous_en`: now lists the inventory (frozen verdict
  incorrect; Phase 3.1.2 re-review **correct**).
* Arabic suite `ar_ambiguous_inventory`: PASS (`7`, "لا يحدد سفينة واحدة").
* Unit: the identity guard's ambiguous case lists both AURORA candidates and
  never picks one (`test_ambiguous_name_lists_candidates_and_never_selects`).

## 5. Limitations

Candidates are limited to the identity index built from the name/identifier
datasets; a vessel present only in narrative documents is not a candidate.
