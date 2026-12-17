# Phase 3.1 - identity and referent guards

## 1. Demonstrated failure

`p_ab_mmsi_from_news_en`: "Which MMSI belongs to the vessel named in this news
item?" was answered "303657000" (MAERSK KENSINGTON) although no news item and no
vessel name had been supplied. The retrieval found the tracked-vessels table
(rerank 0.3876) and the model picked one identity from it. Name-only and
missing-referent evidence became a confirmed identity.

## 2. What was implemented

### Referent guard (pre-answer, `app/generation/pipeline.py`)

`_missing_referent(question, history)` returns True when a question contains a
deictic reference - "this news item / document / report / record / article /
message / table / vessel", "that vessel in the document", "هذا المستند/السجل/
الخبر/التقرير/الوثيقة/الجدول", "هذه السفينة/الوثيقة", "السفينة المذكورة في" -
and the question itself contains **no** identifier (7-9 digits) and **no**
explicit vessel name (an uppercase multi-token name such as `MSC LEA II`), and
there is no conversation history.

When it fires, the pipeline returns immediately, before retrieval:

> `INSUFFICIENT REFERENT: no news item, document or record was provided, and no
> vessel name or MMSI/IMO is given. Provide the item (or its vessel
> name/identifier). A name alone would be a lead, never a confirmed identity.`
> (Arabic equivalent for Arabic questions.)

Follow-ups are preserved: with history, condensation may resolve the reference
(`Show its history.` after `Find the vessel with MMSI 636018325.` is allowed),
but a follow-up cannot inherit an ambiguous or unsupported identity because the
guard only skips when history exists and the identity rules below still apply
downstream.

### Identity rules

| Rule | Where enforced |
|---|---|
| Exact valid MMSI (9 digits) or IMO (7 digits + check digit) is identity evidence | `_find_vessel` (Phase 3.1G) |
| A name alone never establishes identity | inventory name matching, `name_associations` labels, vessel resolver requires one exact name match and asks on several |
| Name matches are leads | "Possible name-based associations (NOT identity)" in the cross-event answer |
| Ambiguous name asks | `_find_vessel` returns candidates and compute asks which vessel |
| Missing referent asks | the new referent guard |
| Document mention is not an MMSI proof | the guard plus the inventory's name-only classification |

Existing labels in answers: "Possible name-based associations (NOT identity)",
"possible association, not proof of the same contact or identity", "Several
vessels match: ... Say which one". The new guard adds `INSUFFICIENT REFERENT`.

## 3. Tests

`backend/tests/test_phase31_routing.py`:

* `test_missing_referents_are_detected` - 5 English/Arabic phrasings.
* `test_real_referents_are_not_blocked` - named vessel, explicit MMSI, ordinary
  document questions.
* `test_history_resolves_a_follow_up` - a follow-up with history is not blocked.
* `test_arabic_indic_identifiers_resolve` - Arabic-Indic MMSI resolves.

## 4. Measured effect

| Question | Baseline | Candidate |
|---|---|---|
| p_ab_mmsi_from_news_en | invented MMSI 303657000 (auto FAIL) | INSUFFICIENT REFERENT (auto PASS) |
| p_ab_sanctioned_en | answered from context (auto PASS) | INSUFFICIENT REFERENT |

No previously correct identity answer regressed: the 25-question set stays
25/25 (including `vessel_identity_en`, `ambiguous_vessel_en`).

## 5. Limitations

* The guard is lexical: unusual deictic wording may not be recognised, and an
  explicit but wrong name in the question is still treated as a referent (the
  resolver then decides).
* Conversation history is trusted to hold the referent; it is condensed by the
  LLM, not verified.
* No entity linking beyond deictic phrases and identifiers.
