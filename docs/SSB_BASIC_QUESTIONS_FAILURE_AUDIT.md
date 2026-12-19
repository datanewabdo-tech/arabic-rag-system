# Basic SSB questions - failure audit

Date: 2026-12-19. Read-only diagnosis; the only exception source is the stored
message error and the API log. Active development baseline: `rag-backend:1.0.18`
(`sha256:3d30932c0811…`); the 1.0.12 image is preserved. No production data was
changed.

## 1. The user-visible error

Both questions were reported as:

`تعذّر إنتاج الإجابة. يرجى المحاولة مرة أخرى.`

That is the frontend's rendering of an SSE `error` event (`answer_failed`), i.e.
the pipeline raised an exception. It is not an answer about the documents.

## 2. Actual exception (from the system, not assumed)

`messages` rows with `error` at 2026-12-19 14:05:58 - 14:08:24 UTC:

```
APIConnectionError: Connection error.
```

The API log at the same time shows `token counting unavailable` with
`httpx.ConnectError: [Errno 111] Connection refused` to the LLM endpoint, and a
second error class from 2026-12-13:

```
HTTP 400: This model's maximum context length is 8192 tokens. However, you requested
900 output tokens and your prompt contains at least 7293 input tokens ...
```

No full traceback is stored by the API (it stores the exception type and
message), and the LLM endpoint was temporarily unreachable at that moment. That
explains the *error message* for both questions at that time: the failure was
after routing, during generation, when the model connection was refused.

## 3. Path trace

| # | Stage | Where | Finding |
|---|---|---|---|
| 1 | Frontend request | chat UI -> `POST /api/chat` (SSE) | sends the question |
| 2 | API endpoint | `backend/app/api/chat.py` | `_prepare` stores the question, then runs the pipeline in a thread |
| 3 | Auth / roles | `app/api/deps.py` | JWT + session; roles from the user's roles |
| 4 | Classification | `app/generation/pipeline.py::_route` | LLM router + regex hints |
| 5 | Structured / document routing | `_ssb_structured`, `_fact`, `_metadata`, ... | see below |
| 6 | Qdrant retrieval | `app/retrieval/search.py` | permission filter inside the query |
| 7 | Reranking | same | cross-encoder |
| 8 | Context assembly | `_format_sources` | token budget |
| 9 | LLM generation | `EnrichmentClient.complete` | **the connection failure occurred here** |
| 10 | Validation / identity guard | `_number_check`, `_identity_post_check` | runs only if generation returns text |
| 11 | Serialization | SSE `answer` / `error` event | `answer_failed` -> the Arabic message |

## 4. What I reproduced

Running both questions now (isolated clone, deployed 1.0.18 code) produced
answers, not exceptions:

* `Show all available SSB vessels` -> route `metadata`, an LLM list of 5 vessels
  from the SSB-vessels report - **not an inventory**.
* `ما أساليب الخداع البحري التي يعرضها التقرير؟` -> route `fact`, an Arabic
  answer citing `houthi.ocr.areng.300dpi.pdf` pages 14/15/3.

So the error message is explained by the transient LLM outage, while the two
questions have separate quality issues (the inventory routing gap and the
cross-lingual fragility of the report question).

## 5. Root causes

1. **Error message (both questions, at that time)**: `APIConnectionError` -
   the LLM endpoint was unreachable; not a retrieval or data problem.
2. **Vessel inventory question**: no deterministic inventory route; it was
   answered as a document-metadata list (see `SSB_VESSEL_INVENTORY_FAILURE_REPORT.md`).
3. **Arabic deception question**: it works, but depends on a single Arabic
   source and re-runs slowly (see `SSB_MARITIME_DECEPTION_RETRIEVAL_REPORT.md`).

## 6. Components affected

`app/generation/pipeline.py` (routing), `app/ssb/inventory.py` (inventory
request parsing and rendering), and the LLM endpoint availability
(operational, outside the application).
