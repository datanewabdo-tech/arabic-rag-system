# Phase 3.1.2C - answer-state completion

## 1. States

`app/generation/answer_state.py` defines the nine required states:
`no_match`, `not_retrieved`, `not_permitted`, `not_ingested`, `missing_input`,
`out_of_coverage`, `relationship_unestablished`, `conflicting_identity`,
`cause_not_recorded`.

## 2. Where each is attached

| State | Source of the answer |
|---|---|
| `no_match` | invalid MMSI/IMO message; no permitted vessel inventory in the ambiguity query |
| `not_retrieved` | generic retrieval not-found (default of `_not_found`) |
| `not_permitted` | ambiguity inventory with no accessible SSB records (after the registry query returns nothing) |
| `not_ingested` | upstream/sample answer and GNSS coverage (from the dataset catalogue/registry) |
| `missing_input` | referent guard; vessel required for visits |
| `out_of_coverage` | dataset-specific coverage guard |
| `relationship_unestablished` | name-only sighting answer; all-vessel proximity |
| `conflicting_identity` | ambiguity inventory |
| `cause_not_recorded` | AIS-gap cause answer |

`not_permitted` is never inferred from an empty retrieval: it comes only from a
registry query showing no accessible records. `not_ingested` comes from the
catalogue/registry status, never from an empty result.

## 3. Propagation

* `Answer.answer_state` (internal object).
* SSE `answer` payload: `payload["answer_state"]` (not persisted - no migration).
* Evaluation runner: recorded per question in the diagnostic artefact.
* Post-processing: `_finish`/`replace` keep the field; the identity post-check
  only fills it when empty.
* Arabic and English answers use the same field.

## 4. Tests

* Unit: every state text and its renderer (routing/coverage/identity tests).
* API/SSE: `test_answer_state_is_in_the_sse_payload` (Postgres-backed) asserts
  `answer_state == "missing_input"` in the actual SSE JSON and `None` for a
  normal answer. It passed against the isolated clone.

## 5. Limitations

The generic retrieval path still reports `not_retrieved` for both "absent" and
"not permitted" - distinguishing them needs authoritative metadata that the
retrieval path does not have. The state is honest but coarse there.
