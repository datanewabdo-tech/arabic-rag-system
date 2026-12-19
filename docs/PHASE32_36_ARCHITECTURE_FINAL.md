# Phases 3.2-3.6 - architecture (final state)

Status: one application, two lanes, plus an evidence/planning layer. All of the
non-negotiable components are preserved (FastAPI, PostgreSQL, Qdrant, Redis/RQ,
DuckDB, BGE-M3 dense+sparse, RRF, bge-reranker-v2-m3, Qwen3-8B-AWQ thinking
disabled, parent/child retrieval, role filtering, SSB deterministic functions).

## Lanes

```
                    FastAPI  (/api/chat, /api/documents, ...)
                       |                     |
        document lane  |                     |  structured intelligence lane
  hybrid retrieval (dense+BM25, RRF)           SSB tables (DuckDB) + inventory
  rerank -> parent expansion                   identity union-find (valid ids)
  context budget -> Qwen3 answer               deterministic query branches
                       \                   /
                        \                 /
                    shared: roles, provenance, answer_state
                              |
                  evidence layer (new, in-memory)
             EvidenceLedger -- Coverage -- claim verifier
                              |
                  bounded planner (new, deterministic)
         tool registry: document / maritime / evidence tools (max 6)
                              |
                  investigation composer (six sections)
```

## What is shared

Authentication and roles (one `document_roles` model), provenance
(`SourceRef` / `Provenance`), answer states (`app.generation.answer_state`),
identity rules (valid MMSI/IMO only, names never identity), evaluation harness.

## What is new and isolated

`app/evidence/` (ledger, coverage, verifier) and `app/planning/` (registry,
planner, investigation) are additive modules. They are not yet called by the
chat answer path; the deployed pipeline is unchanged. This keeps 1.0.19 answers
intact while the new layer is completed.

## What is not present

No graph database, no second vector store, no agent framework, no new model, no
new datastore. Evidence is in memory; no schema migration was made.

## Architectural decisions documented

* Deterministic-first planning; the LLM planner is deferred.
* Identifier-first identity; name matches are leads.
* Separate, never-summed inventory categories.
* Conflicts preserved, never merged.
* Honest abstention over confident guesses.
