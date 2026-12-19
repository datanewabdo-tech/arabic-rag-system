# Phases 3.2-3.6 - security review

Scope: the new evidence and planning modules (`app/evidence`, `app/planning`).
No permission, role or policy was changed.

## 1. Authorization path

* Planner tools receive `roles` (the caller's role ids) and every SSB read goes
  through `load_ssb_tables` / inventory / `dataset_inventory`, i.e. the existing
  `document_roles` filter (and the Phase 2.7 `view_all_ssb_documents`
  permission). No tool bypasses it.
* Document search uses the existing `Retriever` with its Qdrant permission
  filter.
* No new cache or datastore was introduced, so there is no new cache scope to
  get wrong.

## 2. Tool safety

* Read-only tools by default (`ToolSpec.read_only=True`); none writes.
* Arguments validated with Pydantic models; unknown tool names and invalid
  arguments become failed trace steps and are never executed.
* At most 6 tool calls; per-tool result limits and proximity candidate caps.
* No arbitrary SQL and no generated code: the planner dispatches to fixed Python
  functions.

## 3. Prompt injection

Not applicable yet: the deterministic planner never sends retrieved text to an
LLM to choose a tool. When the LLM planner is added, injection tests are a
precondition (deferred, documented).

## 4. Evidence exposure

The ledger is request-scoped in memory and never persisted or shared; the
planner trace contains tool names, validated arguments, timings and counts, not
restricted document text beyond what the user already receives.

## 5. Findings

| Item | Severity | Status |
|---|---|---|
| No new authorization path | - | verified by code review |
| No cache scope issue | - | no new cache |
| LLM planner injection untested | medium (future) | deferred with the LLM planner |
| Trace could expose tool arguments | low | arguments are the user's own input or identifiers |

## 6. Recommendation

Keep the deterministic planner as the default. Add injection tests before any
LLM-driven tool selection.
