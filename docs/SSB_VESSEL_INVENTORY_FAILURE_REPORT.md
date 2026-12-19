# Vessel inventory question - failure report

Question: `Show all available SSB vessels`.

## 1. Why it did not return an inventory

The deterministic inventory engine (`app/ssb/inventory.py`) recognises an
all-vessel request only with a narrow pattern (`all vessels`, `vessels in the
ssb`, Arabic equivalents). "Show all available SSB vessels" has words between
"all" and "vessels", so `parse_request` returned `None`.

The router then classified it as `metadata`; the metadata handler's structured
attempt also found no recognised inventory request, so the question fell back
to vector retrieval and the LLM, which listed five vessels that happened to be
mentioned in two reports. That is a document-mention list, not the vessel
inventory.

## 2. What the inventory now returns

After the fix (§4), the exact question is answered deterministically
(route `table_calc`, source `tracked-vessels.csv`):

```
There is no single vessel total: each category is separate.
- Confirmed vessels by identifier: 808
- Identity conflicts (never merged): 4
- Names with several identities: 7
- Name-only mentions (not identity): 463
- Invalid identifier observations: 2

Datasets examined: ais-contacts, area-contacts, fixes, map-events,
screening-state, ship-sightings, tracked-vessels, vessel-events

Confirmed identities (each with at least one valid identifier):
- mmsi:107000015: MMSI 107000015; names: 107000015; datasets: area-contacts
...
Showing 1-200 of 808 (page 1 of 5). Ask for "page N" or "all".

Scope: SSB records currently ingested and accessible in this system only;
this is not the complete upstream SSB archive. Not ingested: ...
```

## 3. Required distinctions (all present)

| Category | Count | How it is kept |
|---|---|---|
| Confirmed identity | 808 components | valid MMSI/IMO only, no conflict |
| Ambiguous name | 7 names (15 candidates) | listed, never merged |
| Conflicting MMSI/IMO | 4 components | all sides listed, `IDENTITY CONFLICT` |
| Name-only observation | 463 rows / 251 names | separate, labelled NOT identity |
| Invalid identifier | 2 MMSI, 15 IMO | kept as evidence, never joined |

All eight structured SSB datasets are examined - not only AIS fixes - and
records without vessel fields (5,671 map events) are counted separately.

## 4. Fix

* `app/ssb/inventory.py::parse_request`: the all-vessel family now also matches
  `all available (ssb) vessels/ships`, `show all ... vessels`, Arabic
  `جميع السفن`.
* `app/generation/pipeline.py::_route`: when the router says `fact` or
  `metadata` but the real inventory parser recognises the question, it is routed
  to `table_calc`, where the deterministic inventory runs.
* `app/ssb/inventory.py::render` (`all_vessels`): now returns the category
  summary, the datasets examined, and the paginated confirmed-identity list
  with an explicit page line - not a one-line count.

## 5. Limits

* The default answer shows 200 rows (page size setting) of 808; the page line
  states the total and how to request more.
* Source vessel names are noisy (`@(@@@EDA;SKU&;*D2^0`); they are preserved and
  not silently dropped.
* 49 observation documents remain `needs_review` and contribute no points.
