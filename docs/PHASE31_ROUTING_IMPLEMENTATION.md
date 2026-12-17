# Phase 3.1 - routing implementation

## 1. Scope and baseline

| Item | Value |
|---|---|
| Baseline commit | `bed5f32` (end of Phase 3.0) |
| Branch | `phase31-routing-evidence` |
| Commits | `d13b300` (routing, guards), `844c7da` (proximity/observation routing) |
| Runtime for evaluation | `rag-backend:1.0.12` + the branch code (isolated DB clone) |
| Candidate image | `rag-backend:1.0.14-candidate`, `sha256:efd0b4b5369b…` |
| Production | unchanged, `rag-backend:1.0.12` |

## 2. What existed

`app/ssb/query.py::compute` is a long chain of regex-selected branches reached
only when `QueryPipeline._SSB_QUESTION` (pre-filter) and `_SSB_INTENT` match in
`app/generation/pipeline.py::_route`. Before this phase the chain could answer
fixes, vessels, movement, gaps, distance, speed, radius/box, proximity (with two
named vessels), event counts of one kind, and the dataset inventory. It could
not answer vessel names, MMSI/IMO lists, unique vessel categories, per-vessel
dataset associations, confirmed/name-only/conflict lists, documentation
inventory, registry totals, per-kind event counts, events near a position,
visits, or the cause of an AIS gap. 16 of 21 inventory-style questions fell
through to semantic retrieval + the LLM.

## 3. What was implemented

One grouped, ordered routing table (regex block "Phase 3.1" near
`_VESSEL_TOPIC`) and branches in `compute()`:

| Family | Recognition (EN / AR) | Handler |
|---|---|---|
| Documentation inventory | "documentation files", "الوثائق المتاحة" | `_documentation_inventory` (registry, real statuses) |
| Registry totals | "how many SSB records were ingested", "عدد سجلات SSB" | `_registry_total` (documents/versions, never source records) |
| Per-kind event counts | "events of each type", "عدد الأحداث حسب النوع" | `_event_kind_counts` |
| Events near a place | "events near/within", "أحداث بالقرب" | `_events_near` (coords, or a vessel's last position; radius or a stated 50 km default) |
| Live-time guard | today/yesterday/now, أمس/الآن | `_live_time_answer` (historical coverage, no geometry error) |
| AIS gap cause | "what caused the gap", "سبب الفجوة" | `_gap_cause_answer` (cause first, then gaps) |
| Vessel visits | "ports/locations visited", "زارت" | `_visits_answer` (recorded destinations vs inferred stay areas vs positions) |
| Observation categories | "categories of observations", "فئات الملاحظات" | `_category_counts_answer` (dataset families, explicitly not event/vessel types) |

Order inside `compute()`: registry-backed families first, then the existing
dataset inventory, then table-backed families, then the live/events-near
families (before the intent gate), then the existing intent branches, then
visits/gap-cause before the history branch. The pre-filter gained
`visit(ed|s)?`, `locations?` and `zar/زيارة/ميناء/موانئ`; `observations` was
deliberately **not** kept in it after it made "highest concentration of
observations" answer about vessels (see §5).

No autonomous planner, no new tool framework: the existing `compute()` chain
and `SsbResult` provenance are reused.

## 4. Before / after on the demonstrated cases

| Question | Before | After |
|---|---|---|
| Which locations did MSC LEA II visit? | fact route, LLM: "not specified" | deterministic: 2 recorded destination changes (ITGIT, EGEDK), 54 inferred 1-km stay areas, 4,869 positions, "no port names assigned" |
| Which events occurred near MSC LEA II's position? | full AIS history | 3 events within 50 km of the last position, with distances |
| How many events of each type occurred? | not deterministic | ais_gap 197, risk_alert 73, eta_changed 40, dest_changed 37, position_jump 22, sanctions_hit 4, dest_egypt 2, eez_enter 1 |
| Which categories have the highest number of observations? | vessels with most fixes | ingested dataset families ranked, labelled as not event/vessel types |
| How many SSB records were ingested in total? | "not found" | registry: 1,023 documents / 1,023 versions, explicitly a document count |
| Which documentation files are included? | report DOCX list from one README section | 4 registry files with real statuses and searchability |
| Which vessels passed through Suez yesterday? | "no documented boundary geometry" | historical coverage 2026-11-10 → 2026-12-15, asks for a date in range |
| What caused the AIS gap? | full history | "Cause: not recorded", 5 gaps, "not evidence of intent" |

## 5. Regressions caught and fixed during the phase

* The first candidate run answered "Which areas have the highest concentration
  of observations?" with a vessel ranking because `observations` had been added
  to the SSB pre-filter. The word was removed; the question is back to a safe
  `not_found`.
* "Which other vessels were observed nearby at compatible times?" produced an
  unsupported association from the LLM. The proximity trigger now includes
  "nearby at compatible times / compatible times", so the deterministic tool
  asks for two vessels instead.
* A naive name-conflict count (431) was corrected: most of those were a single
  vessel's normal MMSI+IMO pair; the real ambiguous-name count is 7.

## 6. Routing tests

`backend/tests/test_phase31_routing.py`: 16 English/Arabic formulations must be
recognised, 5 existing SSB questions must not be captured, plus the handler and
guard tests (49 tests total in the file). The full suite is 505 passed /
52 skipped.

The deterministic layer of the frozen 25- and 100-question sets was compared
before/after: the 25-question set is 25/25; on the 100-question set the route
changed for exactly 4 questions (`p_xl_redsea_ar` table_calc→fact,
`p_mv_visits_en` fact→table_calc, `p_cd_events_ais_en` and
`p_ab_news_original_en` table_calc→table_calc→fact) and the pass/fail set
improved by 3 with no new failure.
