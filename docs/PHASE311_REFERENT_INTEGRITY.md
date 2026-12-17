# Phase 3.1.1 - referent integrity

## 1. The issue

The Phase 3.1 referent guard (`_missing_referent`) blocked deictic identity
questions with no supplied referent - correctly for
`p_ab_mmsi_from_news_en`, but it also changed `p_ab_sanctioned_en`
("Is the vessel named in this news item sanctioned?") from an answer to
`INSUFFICIENT REFERENT`. In a conversation, a referent may already have been
established in an earlier turn, and the guard must recognise that.

## 2. Investigation

* History is `[(role, content)]` from the last `HISTORY_TURNS` messages
  (`app/api/chat.py::_prepare`).
* Assistant content is LLM output - possibly a summary - and is **not**
  authoritative identity evidence.
* The only structured identity evidence in a conversation is an exact
  MMSI/IMO that the user supplied, or an explicit vessel name/identifier in
  the current question.
* Condensation rewrites the question, but it can also lose a name (observed:
  "Show its history." after an ambiguous AURORA turn condensed without the
  name), so the guard checks the original question as well as the standalone.

## 3. Implemented design

`_missing_referent(question, history)` in `app/generation/pipeline.py`:

1. An identifier or an explicit vessel name in the question itself is a
   referent (name tokens are 2+ uppercase characters so "What" is never a name).
2. Identity deictic/intent ("this vessel", "its MMSI", "which MMSI belongs to
   the vessel", Arabic equivalents) requires an **exact MMSI/IMO supplied by the
   user** in an earlier turn (`_history_referent`, user turns only; assistant
   text is ignored).
3. Vessel follow-ups ("its history", "سجلها") after a vessel-related user turn
   also require an exact user-supplied identifier; a name-only turn is
   clarified again rather than promoted.
4. Document/record references ("this report") may be resolved by condensation
   when any history exists.
5. Otherwise the guard asks for the missing item (`INSUFFICIENT REFERENT`,
   answer state `missing_input`).

No new database or conversation-memory architecture was introduced: history
text plus deterministic identifier extraction is enough.

## 4. Complete conversation tests (real pipeline, isolated clone)

| Sequence | Expected | Observed |
|---|---|---|
| "Find the vessel with MMSI 636018325." -> "Show its history." | resolve to MSC LEA II | resolved: history of mmsi:636018325 (4869 fixes) |
| "Which MMSI belongs to the vessel named in this news item?" (no item) | INSUFFICIENT REFERENT | `missing_input`, refusal |
| "Find the vessel called AURORA." -> "Show its history." | clarify, no arbitrary pick | turn 1: deterministic candidate list; turn 2: `missing_input` |
| "ابحث عن السفينة ذات MMSI 636018325." -> "اعرض سجلها." | resolve | resolved in Arabic |
| "The report mentions the vessel AURORA. What is its MMSI?" | name-only lead, not identity | `missing_input`, no MMSI assigned |

## 5. `p_ab_sanctioned_en`

Standalone it still returns `INSUFFICIENT REFERENT`, because no news item and
no vessel identifier exist in that request - the rule "a missing referent must
still trigger clarification" requires it. The false-abstention class is fixed
where a referent actually exists (identifier in history): the guard no longer
blocks those follow-ups. The response remains an abstention (auto check still
passes) and is now an explicit missing-input statement rather than a silent
answer from unrelated context.

## 6. Tests

`test_phase31_routing.py`: `test_missing_referents_are_detected`,
`test_real_referents_are_not_blocked`, `test_history_resolves_a_follow_up`
(identifier follow-up allowed; name-only follow-up clarified; document
follow-up allowed; assistant clarification is not identity). Arabic cases are
included.

## 7. Limitations

* Referent extraction is lexical (identifiers), not full entity linking.
* A user-supplied *unambiguous* vessel name cannot be reused for a follow-up
  without an identifier (conservative choice, documented).
* The condensed standalone is not verified against the original; the original
  question is checked separately.
