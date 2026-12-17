# Phase 3.1.2A - global identity-safety post-check

## 1. Defect

Identity labels existed only in specific deterministic branches (sighting
name associations, cross-event answers). A generic document, metadata, SQL or
summary answer could still name a vessel without saying that the name match
does not establish identity.

## 2. Implementation

New module `backend/app/generation/identity_guard.py`, applied by
`QueryPipeline._identity_post_check` at the **end of `answer()`**, after the
handler and before the answer is returned (and therefore before the SSE
`answer` event). It covers every route: fact, table_calc, metadata, summary,
compare, chitchat excluded, deterministic SSB answers included, Arabic and
English.

The check is deterministic and evidence-based, never capitalisation-based:

1. It builds the SSB identity index (`app/ssb/inventory.py::name_identity_index`)
   from the name/identifier-bearing datasets only (tracked-vessels,
   ais-contacts, area-contacts, ship-sightings), with the caller's document
   permissions. The full fixes/map-events scan is not needed.
2. It collects the identifiers actually present in the answer **and in the
   evidence text** (`SourceRef.text` - the SQL query/result or the selected
   sections).
3. For each indexed vessel name appearing in the answer:
   * identifier of that identity present in the evidence -> **CONFIRMED
     IDENTIFIER LINK** (no label added);
   * name shared by several identities and no disambiguating identifier ->
     **AMBIGUOUS NAME** with every candidate listed;
   * identity with conflicting MMSI/IMO -> **IDENTITY CONFLICT - DO NOT MERGE**
     with all sides listed;
   * otherwise -> **NAME-ONLY LEAD - NOT IDENTITY**.
4. Name-only sighting names are included from the name-only observations.
5. If the answer already carries a safety label (NOT IDENTITY, POSSIBLE
   ASSOCIATION, AMBIGUOUS NAME, IDENTITY CONFLICT, or Arabic equivalents) the
   check does nothing.
6. Labels are appended after generation, so an LLM rewrite cannot remove them.
   The answer state is filled (`relationship_unestablished` or
   `conflicting_identity`) only when no other state was set.

## 3. Measured behaviour

In the final 100-question Run A, **8 of 100 answers** received a label:
`stats_gaps_en`, `ds_vessel_ar`, `p_narr_dest_en`, `p_narr_sanctions_en`,
`p_narr_egypt_en`, `p_id_ambiguous_en`, `p_cd_sightings_en`,
`p_ds_sightings_en`. Every other answer (92) already had identifier-backed
evidence or no indexed vessel name. No answer was relabelled twice, and no
identifier-backed answer was labelled.

Of those 8, four were already correct and now carry an extra truthful caveat
(the visible evidence did not show the identifier). They were not turned into
incorrect answers; this is recorded explicitly rather than called a
regression.

## 4. Tests

`backend/tests/test_phase312_identity_guard.py` (10 tests): generic document
name-only (EN), metadata name-only, structured identifier link (no label),
ambiguous AURORA (2 candidates), sighting name-only, time-window association
already labelled, conflicting IMO, Arabic name-only label, unrelated proper
noun (no label), multiple vessels with different categories.

## 5. Limitations

* Only vessel names present in the SSB structured data can be checked; a name
  that exists only in narrative text is not in the index.
* Multi-vessel aggregate answers can receive a truthful but noisy caveat (the
  identifiers are not shown in the answer).
* The index is rebuilt per answer (see the performance report); no cache is
  used because permission changes must take effect immediately.
