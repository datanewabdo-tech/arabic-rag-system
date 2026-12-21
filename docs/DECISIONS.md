# Decision log

One entry per significant decision: what, why, alternatives. Newest at the bottom.
Status: **accepted** unless noted.

---

## D-001 — Tooling: uv, Python 3.12, exact pins (Phase 1)

- **What:** `uv` manages `backend/.venv` from `backend/pyproject.toml` + `uv.lock`.
  Python 3.12 (Docker and dev). Every dependency pinned to an exact version. Ruff (lint +
  format) and mypy `--strict`. `make check` = lint + typecheck + licence check + tests.
- **Why:** 3.12 is the version with the broadest support across docling, vLLM and torch
  (approved by the project owner). The lockfile makes offline installs reproducible.
- **Alternatives:** Poetry (slower, no advantage here); pip-tools (fine, but uv also
  manages the interpreter).

## D-002 — Model providers: `local` vs `remote`, guarded by `ALLOW_REMOTE_MODELS` (Phase 1)

*Project-owner decision, 2026-11-29.*

- **What:**
  - Every model group (LLM, embeddings, reranker, OCR, VLM) has
    `<GROUP>_PROVIDER=local|remote` plus `BASE_URL`, `API_KEY` and `MODEL`. `remote` = any
    hosted OpenAI-compatible API, used in development. `local` = vLLM or an in-process CPU
    model, used in production.
  - The client code is the same for both, so switching is configuration only. The LLM is
    called only through `app/generation/llm_client.py`.
  - `ALLOW_REMOTE_MODELS` (default `false`) must be `true` for any remote call. When it
    is on, a WARNING is logged at startup, plus an ERROR if `APP_ENV=production`.
  - The check runs at startup (`validate_model_access`) and again before every call
    (`assert_endpoint_allowed`).
  - A `local` endpoint whose `BASE_URL` is a public host is treated as remote, so a
    misconfiguration cannot leak data. Private IPs, loopback, single-label Docker names
    and `LOCAL_MODEL_HOSTS` count as local.
  - Only synthetic and public data may be sent to remote models.
- **Development hardware:** the 12 GB GPU server is not used during development.
- **Phase 4 benchmark rule:** the LLM comparison must test the actual open-weight
  candidates at the sizes and quantizations that fit 12 GB. They run on a hosted provider
  that serves those exact weights, or on a rented 12 GB GPU, never on a larger cloud
  model. Each report records the serving provider and the quantization
  (`LLM_SERVING_PROVIDER_LABEL`, `LLM_QUANTIZATION_LABEL`).
- **Why:** this keeps development fast while making sure accuracy numbers reflect what
  will be deployed. Classified production data can never reach a hosted API by accident.
- **Alternatives:** separate client classes per provider were rejected because they
  duplicate code paths that could diverge. A single global "offline mode" flag was
  rejected because it is too coarse and cannot catch a misconfigured "local" URL.

## D-003 — No PyMuPDF in delivered code; pypdfium2 as second PDF extractor; licence gate (Phase 1)

*Project-owner decision, 2026-11-29.*

- **What:**
  - PyMuPDF (AGPL-3.0 or paid commercial licence) is not used anywhere in delivered code.
    The second PDF extractor in Phase 2 will be **pypdfium2** (Apache-2.0 / BSD-3).
  - The dev-only corpus generator also avoids PyMuPDF. It uses pypdfium2 to rasterise
    pages and pypdf (BSD-3) for encryption, so no exception was needed.
  - `make license-check` (`scripts/check_licenses.py`) checks every runtime dependency
    of the backend, using the lockfile closure with environment markers evaluated.
    - It fails on GPL, AGPL, SSPL, RSAL, BUSL, Commons Clause, any non-commercial (NC)
      licence, and UNKNOWN licences.
    - LGPL fails unless listed in `scripts/license_allowlist.json` with a written
      justification.
    - It also fails if `backend/app` imports `fitz`/`pymupdf` or a corpus-only library.
  - Dev tools and the `corpus` dependency group are excluded because they are never
    shipped.
- **Why:** the client may use the system commercially, and AGPL obligations would apply
  to the whole delivered product.
- **Alternatives:** buying a PyMuPDF commercial licence (cost, and it is the client's
  decision); pdfplumber/pdfminer.six (MIT, but weaker for Arabic than pdfium).

## D-004 — Valkey instead of Redis for the queue/cache (Phase 1) — *flagged for owner review*

- **What:** the `redis` compose service runs `valkey/valkey:9.2.1-trixie` (BSD-3).
  Clients use the standard `redis` Python package (MIT), which is protocol-compatible.
- **Why:** the spec names Redis. Redis 7.4 is RSALv2/SSPLv1, and Redis 8 adds AGPLv3 as a
  third option. None of these is a clean fit for a commercial on-prem delivery. Valkey is
  the Linux Foundation fork of Redis 7.2 (BSD) and is a drop-in replacement.
- **Alternatives:** Redis 7.2.x (BSD, but at end of life); Redis 8 under AGPL (probably
  acceptable for an unmodified server, but needs a legal opinion). Reverting is a
  one-line image change.

## D-005 — OpenAI Python SDK v3 as the LLM client (Phase 1)

- **What:** `openai==3.60.0` (Apache-2.0). It speaks to vLLM and to hosted
  OpenAI-compatible APIs. The SDK uses `httpx2` internally, so the wrapper and tests use
  `httpx2`, not `httpx`.
- **Why:** one well-known client for every OpenAI-compatible server. No bespoke HTTP code.
- **Alternatives:** LiteLLM (larger dependency surface, not needed); raw httpx (more code).

## D-006 — Logging: standard library with a JSON formatter (Phase 1)

- **What:** `app/core/logging.py` writes JSON lines, including `extra=` fields and
  non-ASCII text unescaped. Human-readable mode is available via `LOG_JSON=false`.
- **Why:** no extra dependency; logs are easy to search and to ship to an audit store.
- **Alternatives:** structlog, loguru (nice, but not needed).

## D-007 — Evaluation schema lives in the backend (Phase 1)

- **What:** `backend/app/evaluation/dataset.py` defines one test-set row (`EvalQuestion`,
  `SourceRef`), the cross-row rules, and JSONL I/O. `eval/` scripts import it.
- **Why:** the admin Evaluation page (Phase 5) must accept the client's own questions in
  exactly the same format, so the schema is part of the shipped application.
- **Alternatives:** a separate `eval` package (would duplicate the schema); plain JSON
  Schema only (loses the cross-field rules).

## D-008 — Question language detection counts words, not letters (Phase 1)

- **What:** `app/core/language.py` takes the majority of **words** by script, with the
  letter count as tie-breaker. Inputs with fewer than 3 letters ("ok", "لا", "2026") reuse
  the previous message's language.
- **Why:** the spec says "count Arabic vs. Latin letters". That misclassifies common Arabic
  questions with English names. Example: `ما موعد إطلاق Project Falcon؟` has 13 Latin vs
  11 Arabic letters, but 4 Arabic vs 2 Latin words. **Deviation from the spec; owner
  review requested.**
- **Alternatives:** a language-ID model (fastText/CLD3): heavier, and unreliable on short
  mixed queries.
- **Revision (Phase 2, owner-approved approach):** the mixed-case tests requested in the
  Phase 1 review found word *ties* that went the wrong way, e.g. `متى يبدأ مشروع Project
  Falcon ERP؟` (3 Arabic vs 3 Latin words). Grammatical function words (question words,
  prepositions, auxiliaries) in each language now count double, because borrowed names
  and codes are almost never function words. All 46 language tests pass.

## D-009 — Synthetic corpus: manifest-driven, verified ground truth (Phase 1)

- **What:**
  - Builders record where every fact is written (`manifest.json`).
  - Expected sources in the test set are resolved from the manifest.
  - Table answers are computed from seeded data.
  - `verify.py` re-extracts each file with independent readers and checks every placement.
  - The dataset build rejects any must-contain value not found in its cited source.
- **Why:** hand-typed page numbers and hand-computed sums are the most likely source of
  wrong "expected answers", and a wrong ground truth silently corrupts every accuracy
  number that follows.
- **Alternatives:** hand-written JSONL (error-prone); LLM-generated questions (not
  verifiable, and would need remote models).

## D-010 — Arabic in rendered images uses Amiri (Phase 1, dev-only)

- **What:** the corpus generator renders Arabic text in images with Amiri (OFL). Word,
  PowerPoint and PDF documents use Noto Naskh Arabic + Noto Sans.
- **Why:** Noto Naskh Arabic has no Latin letters or symbols (`% - / ×`). A single-font
  image renderer would show empty boxes for mixed lines such as "15%" or "2026-02-11".

## D-011 — Conflicting sources are a first-class test category (Phase 2, owner request)

- **What:** category `conflicting_sources`. It needs ≥ 2 files, `source_match: all`, and a
  must-contain value from each side. The corpus has 5 deliberate contradictions (headcount,
  Jeddah opening date, training budget, Q1 revenue, email retention), with 6 questions.
- **Why:** real client data contains contradictions. The expected behaviour is to state
  both values and cite both documents, never to pick one silently.
- **Care taken:** existing questions touching the same facts were checked; they already
  name their document, except q130, which was reworded to name both documents.

## D-012 — Per-unit ground-truth text for extraction metrics (Phase 2)

- **What:** `ground_truth.json` holds the true text of every page, slide, section, sheet
  and image (90 units).
  - Text drawn into pixels is captured at render time (`Image.info["drawn_text"]`), so it
    cannot drift from what was drawn.
  - PDF pages come from the source .docx split at its page breaks.
  - Headers/footers and page numbers are excluded, so the pipeline is expected to remove
    them.
- **Known limitation:** inside Word sections, image text is appended at the end of the
  section rather than at the image's position. Reports therefore show both
  order-sensitive CER and order-insensitive word recall.

## D-013 — PostgreSQL driver: psycopg 3 (LGPL-3.0), allowlisted — *flagged for owner review*

- **What:** SQLAlchemy uses `psycopg[binary]==3.3.9`. It is listed in
  `scripts/license_allowlist.json` with a justification.
- **Why:** it is the standard, best-supported driver. It is imported unmodified as a
  separate package, which LGPL permits in proprietary software. The bundled libpq is under
  the PostgreSQL licence.
- **Alternatives:** pg8000 (BSD-3, pure Python: slower, less common); asyncpg (Apache-2.0,
  async-only, so it would need a second driver for Alembic and the workers).

## D-014 — Ingestion jobs: RQ, resumable stages, chat-load throttling (Phase 2, owner-approved)

- **What:**
  - RQ (BSD) on Valkey, queue `ingest`. The job id is `ingest-<version_id>`, so a version
    is never queued twice.
  - The pipeline is an ordered list of stages. Each stage clears its own previous output
    before writing (idempotent).
  - `ingest_jobs.completed_stage` lets a killed worker resume after its last completed
    stage. An exception marks the version `failed` with a reason, and a retry starts over.
  - Between stages the worker waits while Redis key `chat:inflight` is above
    `CONCURRENCY_INGEST_PAUSE_WHEN_CHAT_INFLIGHT_OVER` (bounded wait).
  - A new version becomes `is_latest` only when it finishes successfully, and only if it is
    the newest successful version, so answers never come from a half-indexed version.
- **Alternatives:** Celery (more features than needed by a solo team).

## D-015 — Ingestion schema (Phase 2)

- **Tables:** `roles`, `documents`, `document_roles` (visibility), `document_versions`
  (unique SHA-256, status, `is_latest`), `units` (page/slide/sheet/section/image/text with
  extraction path, quality score and flags, `needs_review`), `extraction_attempts` (every
  extractor tried, with score: for audit and tuning), `chunks` (parent/child),
  `tables` (DuckDB registry), `ingest_runs` (run-level stats, including LLM calls/tokens),
  `ingest_jobs`, `llm_cache`.
- Users, permissions and chat tables come in Phase 5.
- After Phase 3, schema changes need owner approval (CLAUDE.md §0).

## D-016 — Parser per format; Docling for PDF only (Phase 2) — *flagged for owner review*

- **What:**
  - **PDF:** Docling 2.154 (layout + TableFormer, Docling's OCR disabled; our fallback
    chain owns OCR), using the **pypdfium2** text-layer backend by default. Docling's own
    `docling-parse` backend is used as a second extractor.
  - **.docx / .pptx / .xlsx** (and legacy formats after LibreOffice → OOXML): native
    readers (raw WordprocessingML via lxml, python-pptx, openpyxl).
  - **Text family:** own small parsers.
- **Why (measured on the eval corpus, not assumed):**
  - Docling's default PDF backend broke Arabic. It split the lam-alef ligature and
    reordered the pieces (`الأداء المالي` → `أداء المالي ال`, `استهلاك` → `استهل اك`) and
    reversed word order in table cells (`عدد الموظفين` → `الموظفين عدد`). The pypdfium2
    backend kept both correct and still dropped running headers/footers.
  - Docling's Word backend **dropped footnotes**; its PowerPoint backend **dropped speaker
    notes and chart values**. The spec requires all three, and the OOXML readers capture
    them losslessly.
  - Result: every one of the 104 facts placed in a text layer is extracted into the
    correct unit (`make parse-check`). The 3 expected failures fail with clear reasons.
- **Remaining PDF text-layer defects** (handled by the quality stage, measured by CER):
  - `%10`/`،2024` punctuation placement;
  - mixed codes reordered (`C-2026-118` → `-2026-118C`);
  - mirrored parentheses;
  - tanween words reversed by raw pdfium (`يوماً` → `امويً`).
- **Alternatives:** Docling for everything with supplementary extraction (two code paths
  per format, harder to reason about); pdfminer (weaker for Arabic).

## D-017 — Format normalisation and unknown formats (Phase 2)

- Tracked changes are accepted at XML level **before** any LibreOffice conversion of a Word
  file (`w:del`/`w:moveFrom` removed, `w:ins`/`w:moveTo` unwrapped).
- Legacy `.doc/.rtf/.odt/.wpd/.ppt/.odp/.xls/.ods` are converted to OOXML. The LibreOffice
  `.txt` export is never used.
- **Unknown formats:** plain-text detection runs *before* LibreOffice, a small reordering
  of spec §9d, because LibreOffice only wraps plain text in a document. If LibreOffice
  output has plausibility < 0.9 or Arabic/Latin letter share < 0.3, the file fails. Tests
  found that LibreOffice "converts" random bytes into CJK-looking text, so the output must
  be checked.
- **Encoding detection:** BOM, then strict UTF-8, then Windows-1256 vs ISO-8859-6 scored
  by Arabic-letter share and common Arabic words (charset-normalizer only as an extra
  candidate).
- **Word page numbers:** approximated by rendering the change-accepted .docx to PDF and
  matching each section's first tokens. They are flagged `approx_page`.

## D-018 — OCR engine: Nuqta-Arabic-OCR-0.8B by default (Phase 2, measured)

- **Benchmark** (`make ocr-benchmark`, `eval/reports/ocr_benchmark_20261130.md`). Samples:
  8 text images (2 scanned PDF pages, 2 image-only slides, 1 image embedded in Word,
  3 standalone images) plus 2 diagrams. CPU only, 4 cores.

  | engine | CER | word recall | OCR-only facts found | s/image (CPU) |
  |---|---:|---:|---:|---:|
  | **Nuqta-Arabic-OCR-0.8B** (fp32, transformers) | **0.054** | **0.98** | **9/9** | 30.1 |
  | Tesseract 5.3.4 `ara+eng`, psm 6 | 0.290 | 0.64 | 5/9 | 1.1 |
  | RapidOCR PP-OCRv5 Arabic mobile (onnxruntime) | 0.445 | 0.52 | 3/9 | 0.9 |

- **Observations:**
  - Tesseract misread `2,550.00` as `7,550.00` (a dangerous silent number error) and
    returned almost nothing for an English table image.
  - RapidOCR dropped digits and merged words.
  - Nuqta read the scanned pages and Arabic slides with CER 0.000. Its only weak sample
    was an *English* table image, which it read in right-to-left cell order (all content
    present).
- **Choice:**
  - `OCR_BACKEND=nuqta` is the default. Tesseract stays available as a fast option
    (`OCR_BACKEND=tesseract`) for bulk scans where speed matters more than accuracy.
  - Nuqta can also be served through any OpenAI-compatible endpoint, such as vLLM on the
    GPU server (`OCR_BASE_URL`).
- **Not shipped:** RapidOCR's Arabic output needs `python-bidi` (LGPL). It is installed
  only in the dev `ocr-bench` group.
- **Not measured on CPU:** Nuqta-4B and QARI-OCR (see GPU_REMEASURE).
- **Excluded:** Baseer (`Misraj/Baseer__Nakba`), which is CC-BY-NC-SA (non-commercial).

## D-019 — Vision model for charts/diagrams: Qwen3-VL-4B-Instruct, OCR-grounded (Phase 2)

- **Measured on the corpus org chart** (who reports to whom):
  - Qwen3-VL-2B, with three prompts: wrong every time. It placed Operations/HSE under the
    CEO, then under Finance.
  - Qwen3-VL-4B (bf16, CPU, 43 s): all 7 relations correct.
  - On the bar chart, the 2B model read the values correctly but garbled the Arabic title
    and repeated whole paragraphs.
- **Choice:**
  - Qwen3-VL-4B-Instruct (Apache-2.0) in bf16.
  - The prompt includes the OCR text and asks for structure (relations, category → value,
    rows), using the OCR labels verbatim.
  - The loop guard also cuts repeated paragraphs.
  - A description is produced when OCR finds fewer than `VLM_DESCRIBE_BELOW_WORDS` (25)
    words.
- **Production note:** 4B in bf16 (~9 GB) cannot share the 12 GB GPU with vLLM. It runs on
  the server CPU as background ingestion. A multimodal Phase-4 LLM candidate could take
  over this role (to evaluate in Phase 4).

## D-020 — Tables: layout-agnostic header detection; one DuckDB file per version (Phase 2)

- **Header detection:**
  - Leading single-value rows become the caption (keeps units such as "بآلاف الريالات").
  - Header rows are rows with text where the body has numbers or dates, or rows whose
    values repeat horizontally (merged spans). Up to 4 rows, joined per column
    (`2026 / الربع الأول / مخطط`).
  - Empty rows split tables. Single-value text lines with no table become notes text.
  - Totals rows (`الإجمالي/المجموع/Total`) are flagged in `is_total_row` and noted in the
    schema description, so aggregates do not double-count.
- **Storage:** every version gets its own DuckDB file under its derived storage prefix.
  Text-to-SQL (Phase 4) will attach only the files of versions the user may read, as
  read-only. This also avoids DuckDB's single-writer lock across workers.
- **Evidence:** `make tables-check` reproduces 21/21 calculation answers of the test set
  with SQL over the extracted tables (Arabic column names, 3-row merged headers, dates,
  CSV/TSV, legacy .xls).

## D-021 — Model licences (all models used so far)

| Model | Use | Licence | Status |
|---|---|---|---|
| docling-project/docling-layout-heron, docling-models (TableFormer) | PDF layout, tables | Apache-2.0 / CDLA-Permissive-2.0 | in use |
| SalahALHaismawi/Nuqta-Arabic-OCR-0.8B (base Qwen/Qwen3.5-0.8B, Apache-2.0) | OCR (default) | Apache-2.0 | in use |
| Qwen/Qwen3-VL-4B-Instruct | chart/diagram descriptions | Apache-2.0 | in use |
| Qwen/Qwen3-VL-2B-Instruct | evaluated, rejected (D-019) | Apache-2.0 | not used |
| Tesseract 5 + tessdata `ara`/`eng` | OCR (fast option) | Apache-2.0 | available |
| RapidOCR PP-OCRv5 Arabic/det models | evaluated | Apache-2.0 (needs LGPL python-bidi) | bench only |
| Misraj/Baseer__Nakba | candidate | **CC-BY-NC-SA-4.0 (non-commercial)** | **excluded** |
| NAMAA-Space/Qari-OCR v0.3 / v0.4 | candidate | Apache-2.0 | not yet measured |
| BAAI/bge-m3, BAAI/bge-reranker-v2-m3 | embeddings / rerank (Phase 2-3) | MIT / Apache-2.0 | planned |

## D-022 — Chunking, embeddings, sparse search, Qdrant layout (Phase 2)

- **Chunking (§5.2):**
  - Sentence split on `. ؟ ? ! ؛` and line breaks, protecting decimals and common
    abbreviations (`م.`, `د.`, `Eng.`, `Dr.`, …).
  - Children of up to 400 bge-m3 tokens with 1 sentence of overlap; parents up to 1,500
    tokens; never across units.
  - Headings open the next chunk.
  - Tables are atomic unless too large, then split by rows with the header repeated.
    Typed tables (sheets/CSV) become `column: value` row groups, so every chunk carries
    its own headers.
- **Contextual header** (embedded with each child): `Document | Section | page/slide/sheet/
  lines`, in the document language, plus the LLM description when available.
- **Dense:** BAAI/bge-m3 via transformers (CLS pooling + L2 normalisation, as the model
  authors specify), CPU by default. A sanity check on 3 sentences gave Arabic↔English
  translation similarity 0.845 vs 0.422 for an unrelated pair.
- **Sparse:** BM25 over §6-normalised tokens. Documents store BM25 TF weights; Qdrant
  applies IDF (`Modifier.IDF`), so no global statistics are kept. This is the spec's
  "BM25 on normalized text" option. bge-m3's learned sparse vectors can be compared in
  Phase 3 by measurement.
- **Qdrant:** physical collection `chunks_bge-m3_v1` behind alias `chunks`.
  - Payload has every §5.2 field plus text, header and line range.
  - Payload indexes on `allowed_role_ids`, `is_latest`, `document_id`, `version_id`, … so
    the permission and latest-version filters run inside the query.
  - New versions are indexed with `is_latest=false`, flipped on promotion; superseded
    versions' points are deleted (originals kept in storage).

## D-023 — Enrichment in development: Qwen3.5-9B on Hugging Face Inference — *needs owner decision*

- **Owner decision was:** Hugging Face hosted API with **Qwen3-8B**. Qwen3-8B is **not
  served** by the Hugging Face router (checked 2026-11-30: 105 models listed; Qwen
  options include Qwen3.5-9B, Qwen3-14B, Qwen3-32B…).
- **Configured instead (config only, flagged):** `ENRICH_MODEL=Qwen/Qwen3.5-9B`
  (Apache-2.0, ~9.7B params). It is the closest in the size class deployable on 12 GB
  (≈5.5 GB at 4-bit). Changing it is one setting; the cache is keyed by model, so
  switching re-generates outputs.
- **Current blocker:** the account has **no Inference Providers credits**. The router
  returns HTTP 402: "Purchase pre-paid credits to continue using Inference Providers.
  Alternatively, subscribe to PRO".
- **Behaviour (as required):**
  - The first 402 opens the circuit breaker.
  - Chunks are marked `description_status=skipped_unavailable` (the triggering call is
    `failed`), and document summaries record the error.
  - Ingestion completes normally, and calls/failures/skips are counted per run.
  - Once credits exist, re-running the `enrich` and `embed` stages fills the gaps;
    nothing else needs re-processing.

## D-024 — Extraction fixes found by the full-corpus measurement (Phase 2)

Found by scoring every page against ground truth (`eval/reports/phase2_ingestion_*.md`):

- **pdfium RTL layout defects:** three new repairs. They apply to PDF text layers only
  (`repair_arabic(pdf=True)`); Office and text formats get only the word-level repairs.
  - A word ending in tanween-alef comes out as lone alef + reversed stem + lone fathatan:
    «ا ءدب ً» → «بدءاً», «ا رابتعا ً» → «اعتباراً». A lone alef or a lone mark is never a word,
    so the pattern is unambiguous.
  - A sentence-final full stop placed before a line-final number: «عام .2027» → «عام 2027.».
  - Brackets pdfium cannot place in RTL runs come out as isolated `(` `)` tokens in the
    wrong places. Their true position cannot be recovered from the text, so isolated
    brackets are removed. This happens only on lines whose bracket sequence is malformed,
    so «( أ ) مع ( ب )» is kept.
  - Each repair is still chosen only if the repaired text scores at least as well as the
    direct text, and is recorded as an attempt (`direct+repair`).
- **Arabic PDF tables:** Docling returns cells in visual left-to-right order. Tables that
  are mostly Arabic are reversed to logical order (first column = rightmost), the same
  rule as slide shape ordering. SQL over DuckDB was unaffected (columns are named), but
  the Markdown given to the LLM now reads in the right order.
- **Ground-truth fixes (eval only):**
  - Text boxes were counted twice in .docx truth: the anchor paragraph's text already
    contains the nested text-box paragraphs.
  - The HTML `<title>` was counted as page text. Ingestion keeps it as metadata.
  - Navigation (`<nav>`) stays in the truth although ingestion drops it on purpose, so the
    HTML page shows a small, explained recall loss.
- **Measurement rules:**
  - Vision descriptions are never CER-scored.
  - OCR of one image inside a larger unit is scored by word precision, not CER.
  - JSON/XML are compared on leaf values.
  - Each extraction attempt records its scope (`unit` or image `region`), so attempts
    are compared like-for-like.

## D-025 — Real-world corpus (Phase 2)

- `eval/real_world/sources.yaml` lists 21 public files: 9 Arabic reports and government
  documents (World Bank, UN/ESCWA, Saudi MOH), 2 slide decks exported to PDF, 3 scans (an
  1886 Arabic book, a 1999 UN document), 4 Arabic Word templates (NCA, EXPRO) and 4 HDX
  Excel files.
- Committed: URLs, publisher, licence note, `sources.lock.json` (SHA-256 and size of each
  original). Not committed: the files themselves (`files/`, `originals/` are gitignored).
  A changed upstream file is refused unless `--update-lock`.
- Long PDFs are cut to their first 8-12 pages (CPU OCR/VLM time).
- Ingested into a **separate** database, Qdrant collection and storage (`make
  real-world`), so they never mix with the synthetic evaluation corpus.
- **Gaps, stated honestly:**
  - No genuine Arabic .pptx was downloadable (decks sit behind forms or are published as
    PDF exports), and the only legacy .doc candidate was unreachable.
  - Files dropped into `eval/real_world/files/` are picked up by the report.

## D-026 — Review fixes: RTL column order, definite-article quality signals (Phase 2)

Found while answering the owner's Phase 2 review questions:

- **CER breakdown** (`make cer-breakdown`):
  - On the direct path, almost all remaining CER is reading order, not wrong characters.
  - Words were compared order-free after punctuation and orthographic normalisation.
    PDF, Word and slide units had no missing or spurious words.
- **Two-column Arabic PDF pages:** Docling read the left column first.
  - `rtl_reading_order` now reads columns right to left on Arabic-dominant pages.
  - Full-width blocks (titles, wide tables) split the page into bands.
  - Bands with a single column are unchanged.
- **Damage test** (`make quality-damage-check`): fully reversed Arabic was **not**
  rejected.
  - The ة/ى-initial signal fired, but the word repair fixed exactly those marker words.
  - The rest of the text stayed reversed, and the repaired text scored as clean.
- **New signals in `assess`** (calibrated on every ingested unit; real minimum vs damage):
  - **Reversed article:** words ending in «لا» / (those + words starting with «ال»).
    - Real text: 0.00 in all units.
    - Fully reversed text: ≈ 1.0.
    - Penalty above 0.3; needs ≥ 8 article-like words.
  - **No articles:** share of «ال»-initial words below 3 % with ≥ 40 Arabic words.
    - Real minimum: 13 %.
    - Random letters: ≈ 0 %.
    - The score is halved.
  - Known limit: sparse reversal (e.g. 10 % of words) is below both thresholds. Only the
    marker-letter signal and the repairs act on it; see the damage report.
- **Symbols inside words** (`noisy_tokens`): the share of tokens with a symbol inside
  them, after stripping edge punctuation. `- . , / : _ @ ' % + & ( )` are allowed, so
  codes, amounts, e-mails and URLs pass.
  - Real units: at most 6.7 % (a receipt's «×»). Random noise: ≈ 65 %.
  - Penalty above 20 % with ≥ 20 tokens.
- **Empty direct text on a PDF page that has a text layer** now tries the second
  extractors before OCR (exact and cheaper). Before, it went straight to OCR.
- **Second-extractor ties** go to pdfium+repair. Docling's other backend detaches «ال»
  (D-016), and both scored 1.0 in the damage test.
- **Damage-test harness bug fixed:** OCR results were cached by the first 4 KB of the page
  image. Those bytes are blank on every page of the same size, so pages shared one OCR
  result. The cache is now keyed by a hash of the whole image.
- **Short pages** (about 20 words) escaped the first version of these signals. Minimums
  are now lowered:
  - Articles from 15 Arabic words: the real minimum share is 13.3 % already at 14 words.
  - Noisy tokens from 8 tokens.
- **Systemic reversal:** when more than 10 % of a PDF page's Arabic words look reversed,
  the word repair is not used and the page goes to the fallbacks. Real pages had at most
  4.3 % (sporadic tanween defects, which the repair fixes).
- **Known limits, measured by `make quality-damage-check`:**
  - **Sparse reversal** (10 % of words) is mostly not rejected. CER stays at 0.04-0.08:
    the pages remain readable and lose a few words to search.
  - **Page OCR of a two-column page** (Nuqta, full page) recovered only 67 % of the
    content words. Open item for a later phase: OCR per layout region, i.e. columns cut
    by Docling's layout model.
  - **pdfium's raw text** of the contract page has none of the page's table cells. As a
    fallback it loses that table (recall 0.82).

## D-027 — Incremental ingestion and a fast iteration subset (owner instruction)

- **Stage fingerprints** (`app/ingestion/fingerprint.py`): each stage's output records
  `sha256(file sha256 | stage code version | previous stage's fingerprint)`.
  - The code version hashes the stage's source files and the settings sections it reads.
  - Secrets are masked. Model paths are reduced to the folder name, so the hash is the
    same on every machine.
  - Hashing source (instead of a manual version number) over-invalidates on comment
    edits. It never skips a stage whose code changed.
- **Re-running:** `ingest` on known files, and the new `reprocess [--only GLOB] [--dry-run]`,
  run each version only from its first stale stage. A finished version is moved back
  through allowed status steps (`_rewind`). Versions whose fingerprints all match are
  skipped.
- **OCR/vision cache:** the `model_output_cache` table, keyed by engine + `ocr.py` source +
  OCR/VLM settings + a hash of the image pixels (and, for vision, the language and the
  grounding OCR text).
  - A quality-stage change re-scores pages without repeating 8-100 s of CPU model time
    per image.
  - Failures are not cached, and cache errors never fail ingestion.
- **Fast subset** (`eval/subset.yaml`, `make subset`):
  - 8 synthetic files (two-column RTL, pdfium defects, scan, image-only slide, image-only
    fact, diagram, table header detection, legacy .doc) and 3 real-world files (slide
    PDF, Word template, Excel).
  - Reports are written with a `_subset` suffix.
  - The whole corpus (`make full-eval`) is run once, at the end of a phase.
- **Migration** `9c2d4e1f7a10` adds `ingest_jobs.stage_fingerprints` and
  `model_output_cache`. Versions ingested before it have no fingerprints, so their first
  `reprocess` runs every stage once.

## D-028 — Known limitations at the close of Phase 2 (revisit on the GPU server)

Recorded instead of fixed now (owner decision); each item is also in
`docs/GPU_REMEASURE.md`.

1. **Page OCR of multi-column pages:** Nuqta-Arabic-OCR-0.8B on a full two-column page
   recovered 67 % of the content words. Candidate fix: OCR per layout region (columns
   from Docling's layout model), and/or the 4B OCR model on GPU.
2. **pdfium raw text drops table cells** on the contract page (recall 0.82 as a
   fallback). When the primary text is unusable and pdfium wins, tables on that page can
   be lost. Candidate fix: merge Docling table cells into the pdfium fallback, or prefer
   OCR for pages with tables.
3. **Quality thresholds** (article signals, noisy tokens, systemic reversal, min score
   0.75) are calibrated on the synthetic corpus plus only the first real-world reports
   available at calibration time. Re-calibrate on the full real-world corpus and on
   production-like documents.
4. **Sparse reversal** (≈10 % of words reversed) is mostly not rejected (CER 0.04-0.08).
5. **Vision descriptions are slow on CPU** (≈49 s per image; ≈16 min for one 10-page
   report with 17 images). Decorative images (logos) are described too. Candidates: GPU,
   skipping images that repeat on many pages, and a minimum image area.
6. **The real-world report** was produced with the code from before the last
   second-extractor change: systemic reversal is no longer patched in the pdfium fallback
   (D-026). That change affects only pages whose raw pdfium text has more than 10 %
   reversed words. Its effect on the real-world corpus is checked in the Phase 2 summary.

### D-023 update — exact enrichment error (2026-11-30)

- **Full response from the HF router:**
  `HTTP 402 {"error":"Purchase pre-paid credits to continue using Inference Providers.
  Alternatively, subscribe to PRO to get monthly included credits."}`
- **Network and authentication are fine:** the request reached the router and got an
  answer, and `GET huggingface.co/api/whoami-v2` returns 200 with the injected token.
- **Remedy (account side, nothing to change in the environment):**
  - add pre-paid Inference Providers credits or a PRO subscription to the account that
    owns the token, or
  - use a token of an organisation that has credits.
- **Logging fixed:** failure reasons now include the provider's error message from the
  response body. Before, they said only "Error code: 402".

## D-029 — Real-world findings at Phase 2 close: known limitations (not fixed now)

Measured on the 21 real-world files: `eval/reports/real_world_extraction_*.md` and
`repair_signals_real_world_*.md`. Owner decision: no new fixes in Phase 2.

1. **The word-reversal repair over-fires on real Arabic PDFs.** It fired 329 times on 30
   of 105 pages:
   - 44 matches start with ة/ى (genuine reversals);
   - 217 are kashida-justified fragments starting with tatweel («ــه» → «هــ»);
   - 14 start with a detached hamza mark («ٕعداد»);
   - 54 are other.
   On pages where the repair reached the final text (49 matches), 15 are tatweel or
   hamza false positives. Most affected pages were already broken (split letters) and
   went to a fallback.
   The same marker-letter *signal* pushed 2 good MOMAH slide pages (kashida text) below
   the threshold. They were OCR'd and the result was correct, so the cost was CPU time.
   Candidate fix: drop tatweel and combining marks from the reversed-start test and
   require ة/ى.
2. **`<placeholder>` fields** in government templates («<اسم الجهة>») count as "symbols
   inside words". 3 template units were flagged needs_review and are not indexed. That is
   a false positive.
   Candidate fix: allow `<` `>` at token edges.
3. **Blank and solid-colour PDF pages** (4 blank, 1 dark: no ink, no text layer) are
   flagged needs_review ("no text"). They should count as empty pages, not as a review
   task.
4. **Old UN PDFs with a broken legacy font mapping** (A/AC.96/917, 1999) were correctly
   rejected on every page and recovered by OCR. The same holds for the archive.org OCR
   layer of the 1886 scan.
5. **Thresholds** (D-028 #3) are still calibrated mostly on synthetic data. The real-world
   pages above the threshold were not reviewed one by one; only flagged pages and repair
   examples were.
6. **Vision was off** for the real-world run (owner decision; CPU cost). Images there got
   OCR text only. Vision timing on the first two real reports, before it was switched
   off: 20 images, mean 237 s, median 298 s, max 763 s, 79 min in total. Part of that
   ran while another CPU job was running.

## D-030 — Phase 3 retrieval decisions (2026-11-30)

Evidence: `eval/reports/phase3_summary.md`.

1. **Not-found threshold `RETRIEVAL_RERANK_MIN_SCORE=0.22`.** Calibrated on the synthetic
   set: it keeps 99 of 102 answerable questions and drops 12 of 15 must-refuse ones. The 3
   must-refuse questions that pass are unanswerable questions with on-topic chunks, so the
   generator must decline them.
2. **Chunk descriptions stay on.** After the reranker they make no difference (97.1 %,
   MRR 0.946 either way). Before it, they raise hit@5 from 95.1 % to 97.1 % and MRR from
   0.892 to 0.903. Cost: one enrichment LLM call per chunk at ingestion.
3. **Known limitation: cross-lingual rerank scores are low.** The 3 answerable questions
   that fall below the threshold are cross-lingual, with the right chunk at rank 1 and scores
   of 0.02–0.06. Candidate fix (not done): also rerank against the translated query and
   take the max score. Re-measure on the GPU with the production LLM's translations.
4. **Known limitation: the CPU reranker takes about 21 s per query for 30 candidates.**
   This exceeds the chat budget. It needs the GPU or ONNX int8, and the candidate count
   must be measured on the server.
5. **Known limitation: empty translations.** The free-tier Gemma sometimes returns only
   reasoning, so the query falls back to the original language (3 of 117 queries; all
   still hits).
6. **Per-minute 429s that outlast the retries now count as ordinary failed calls**, not as
   an exhausted daily quota. The old behaviour opened the breaker for 15 minutes and
   skipped 7 documents' descriptions when two processes shared the free quota.

## D-031 — Phase 4 generation decisions (2026-12-01)

Evidence: `eval/reports/phase4_summary.md`, `answers_gemma4-26b_20261201` (first full run),
`answers_gemma4-26b_v2_20261201` (after the fixes below).

1. **Rerank threshold gates the query, not each hit.** If the top hit scores at least
   `RETRIEVAL_RERANK_MIN_SCORE` (0.22), every hit scoring at least `RETRIEVAL_RERANK_KEEP_SCORE`
   (0.01) is kept. The old per-hit cut dropped the second source of compare and
   conflicting-source questions (q100, q131, q134, q135, q205).
2. **Cross-lingual rescue.** When the top score is below the threshold and a translated query
   exists, the first `RETRIEVAL_CROSS_LINGUAL_RESCORE` (10) candidates are reranked against the
   translation and keep the max of the two scores. This fixed q111 and q113. q128 is still
   wrong: its source is now kept, but the answer reads as "not stated".
3. **SQL prompt v2** (`sql.v2.yaml`):
   - excludes total rows;
   - returns the identifying columns plus the compared value;
   - uses descriptive aliases.

   Results of 3 rows or fewer are given to the generator as `column = value` lines, so a
   header such as "2025" is no longer read as the answer.
4. **Compare retrieval** keeps up to 5 documents (2 sections each), up from 3.
5. **Metadata answers** include the passage that matched for each document.
6. **Dataset notes, labels unchanged:**
   - q186 is labelled "unanswerable", but the staff directory lists 20 employees with
     city = جدة, so the "wrong" answer is arguably right.
   - q170 is labelled `table_calc` but routed to `fact`; the answer is correct.
   - q100's must-contain check expects "4", and the answer writes "أربعة".
   - q080's answer names the right project without its ID.
7. **Free-tier artefacts, not model quality:**
   - HTTP 503 "high demand";
   - Gemma 4 sometimes returns only reasoning (q157);
   - the judge model's breaker opened during one resumed segment, and the missing verdicts
     were filled with `answer_eval --rejudge-missing`.
8. **Only one candidate could be evaluated.**
   - Groq returns 401 (no key), and `models.github.ai` returns a plain "OK" stub through the
     proxy.
   - The only Gemma models on the Gemini API are Gemma 4 26B-A4B and 31B, and neither fits
     12 GB (26B-A4B Q4_K_M is about 17 GB).
   - The Phase 4 numbers are therefore a full-precision stand-in. Choosing a model that fits
     12 GB (for example Qwen3-8B / 14B AWQ, or Gemma 3 12B QAT) stays open until a backup key
     is available or the GPU server is up. See GPU_REMEASURE #19.

## D-032 — Phase 4 follow-ups (2026-12-01, owner instructions after Phase 4 approval)

1. **The LLM is chosen on the GPU server.** The plan is recorded in GPU_REMEASURE #19:
   - (a) 2–3 quantized models that fit 12 GB, each run through the full answer evaluation;
   - (b) gemma-4-26b-a4b-it with partial CPU offload (llama.cpp), measured for accuracy,
     speed and concurrency.
2. **Reranker on the GPU in production.**
   - `profile_12gb` now sets `RERANKER_DEVICE=cuda` and `RERANKER_FP16=true` (half precision
     applies only on CUDA). `VLLM_GPU_MEMORY_UTILIZATION` is 0.85 (was 0.90), which leaves
     room for the reranker.
   - The unused `RERANKER_USE_ONNX_INT8` flag was removed: nothing read it. ONNX int8 on CPU
     remains a fallback option if the VRAM budget doesn't fit (GPU_REMEASURE #22).
   - `RETRIEVAL_CANDIDATES` defaults to 20 (Phase 3 used 30). This is not re-measured
     (GPU_REMEASURE #23).
3. **The LLM context budget is enforced.** Source text given to the generator is limited to
   (`LLM_MAX_CONTEXT_TOKENS` − 1400 reserved tokens) × 2.5 characters, capped at 14,000.
   Before this change `LLM_MAX_CONTEXT_TOKENS` was not used at all.
   - At 8192 tokens nothing changes (the cap of 14,000 applies).
   - At 4096 tokens about 6,700 characters fit.
4. **Dataset and grader corrections**, applied by re-scoring stored answers with
   `answer_eval --rescore` (no answers were regenerated):
   - q186 is now `table_calc`: the staff directory lists 20 employees with city = جدة. The
     value comes from the new computed fact `staff.jeddah_count`.
   - Number words equal digits (أربعة = 4, four = 4; 0–20 and the tens; compound numbers
     are not converted).
   - An ID that the expected answer writes as `ID (Name)` is also satisfied by the name
     alone (q080).
   - Rows re-scored after a relabel have no checkable location; they are left out of the
     file + location metric.
   - Gemma 4 26B-A4B v2 after re-scoring: 94.1 % → **96.6 %** (q080, q100, q186 changed to
     correct), correct "not found" 100 %. v1: 85.7 % → 87.4 %.
5. **Quick Groq check** (fast subset of 28 questions, 2 per category; judge not run; same
   retrieval with 30 candidates). The only model near 8B on Groq is ALLaM 2 7B (SDAIA;
   public model card ALLaM-7B-Instruct-preview, Apache-2.0).

   | metric (same 28 questions) | ALLaM 2 7B (Groq) | Gemma 4 26B-A4B (v2, re-scored) |
   |---|---:|---:|
   | accuracy | 60.7 % | 100 % |
   | accuracy, answerable | 50.0 % | 100 % |
   | correct "not found" | 100 % | 100 % |
   | language match | 100 % | 100 % |
   | citation correct (file) | 47.6 % | 100 % |
   | numbers found in sources | 89.2 % | 100 % |
   | conflicting sources | 0 % | 100 % |
   | permission leaks | 0 | 0 |

   - ALLaM missed most table questions (4 SQL failures, 2 fallbacks to fact), comparisons,
     summaries, conflicting sources and one version question, and emitted 2 invalid
     citation markers.
   - Groq serves it with a **4096-token context**, so sources were cut to about 6,700
     characters. This handicaps it compared with an 8k deployment. Groq doesn't state the
     precision.
   - Conclusion: no evidence that a 7B model reaches the pipeline's accuracy on this set.
     The server comparison (#19) should include a 12–14B model.
6. **Condense history** uses `HISTORY_TURNS` messages; it was hard-coded to 6.

## D-033 — Phase 5 backend API decisions (2026-12-01)

Evidence: `docs/PHASE5_API.md`, `backend/tests/test_api.py`.

1. **Dependencies** (pinned to releases at least 2 weeks old, all permissive licences):
   - fastapi 0.163.2 (MIT) and starlette 1.10 (BSD-3)
   - uvicorn 0.54.0 (BSD-3)
   - argon2-cffi 25.1.0 (MIT)
   - PyJWT 2.15.1 (MIT)
   - python-multipart 0.0.33 (Apache-2.0)
2. **Auth.**
   - Passwords use argon2id (library defaults), rehashed on login when the parameters are
     outdated. The password policy (length, character classes, not containing the username)
     is enforced on create, reset and change.
   - Access JWTs (HS256) last 30 minutes. Refresh tokens are stored server-side and rotate
     on every use; reusing a rotated token revokes all of that user's refresh tokens.
   - After `AUTH_LOCKOUT_THRESHOLD` failures the account locks for `AUTH_LOCKOUT_MINUTES`;
     admins can unlock.
   - New users get a temporary password and `must_change_password`.
3. **RBAC** as specified, seeded idempotently at startup; the seed never removes
   administrator grants.
   - Added `view_evaluation`, so the auditor can read evaluation results without running
     them.
   - The roles table is the same one used for document visibility.
4. **Document visibility in the API vs chat.**
   - The API shows a document to holders of one of its roles, to its uploader (new
     `documents.created_by`), and to holders of `view_all_documents_admin`.
   - Chat retrieval stays stricter: only the user's roles, applied in the Qdrant query.
   - Without the uploader rule, an uploader couldn't manage files uploaded with the default
     `chat_user` visibility.
   - Invisible documents and others' conversations return **404**, not 403, so their
     existence isn't revealed.
5. **Delete is a hard delete:** Qdrant points first, then derived files, the original (unless
   another version shares it) and rows via `ON DELETE CASCADE`. Classified data must really
   go. A soft-deleted copy would also block re-uploading the same file, because the SHA-256
   duplicate check would still match it. The audit log keeps title, file names and actor.
6. **Re-process** queues a version from a chosen stage (`parse` … `finalize`). Earlier stage
   outputs are kept, and OCR and vision results come from the output cache.
   - Page-level re-processing re-runs the whole version, because there is no per-unit
     override yet. Limitation.
7. **Chat streaming.** The SSE events are `conversation`, `queued` (position), `started`,
   `answer` (the stored message with sources) or `error`, then `done`.
   - Raw tokens are **not** streamed. The pipeline validates citations, runs the language
     post-check and normalises "not found" before the user sees anything, so streaming
     tokens would show text that may then be replaced.
   - Revisit with the local vLLM if time to first token matters more than that guarantee.
8. **Concurrency.** An in-process limiter allows `CONCURRENCY_CHAT_MAX_INFLIGHT` answers at a
   time and `CONCURRENCY_CHAT_QUEUE_MAX` waiting (a full queue gives an `error: queue_full`
   event).
   - The in-flight count is mirrored to Redis (`chat:inflight`) so ingestion throttles
     itself.
   - The limit is per API process; run one uvicorn worker, because vLLM batches anyway.
9. **History.**
   - Titles are the first 80 characters of the first question; no extra LLM call.
   - Condensing uses the last `HISTORY_TURNS` messages. A rolling summary of older turns
     (§10) is **not implemented** yet. Limitation.
   - Audit `question_asked` stores the character count only, never the text.
10. **Citations open the source.**
    - `GET /versions/{id}/locate?page|slide|sheet` returns the unit, with its text blocks
      and PDF-point boxes plus the page size, for highlighting.
    - `GET /units/{id}/image` returns the rendered page (PDFs), or the original for image
      documents (TIFF and BMP converted to PNG).
    - Office and text formats have **no page images** (only PDF pages were rendered in
      Phase 2), so their citations show the extracted text with the passage highlighted.
      Rendering Office pages through LibreOffice is an ingestion change left for later.
11. **Evaluation page.**
    - Sets of questions with must-contain values, expected files, expect-not-found and
      roles. Runs go through the same pipeline and the **same grader** as the offline
      evaluation (`app.evaluation.grading`).
    - Runs execute in an API thread, one question at a time, and are saved after each
      question. On API restart, unfinished runs are marked `interrupted`.
    - There is no LLM faithfulness judge on page runs; numbers are checked against the
      sources instead.
12. **Settings page** edits five runtime keys:
    - `default_document_roles`
    - `ui_default_language`
    - `digit_style`
    - `history_turns`
    - `admin_can_view_deleted_history`

    Values are validated, stored in `app_settings`, applied immediately and audited.
    Model, device and retrieval settings stay in env: a model swap is a config change plus
    a restart.
13. **CORS** is off unless `CORS_ORIGINS` is set (dev only); production serves the frontend
    on the same origin.
14. **Dev database.** The `rag` database was one migration behind
    (`9c2d4e1f7a10`, incremental ingestion); applied while adding the Phase 5 migration
    (`b15b3392f7e1`).

## D-034 — Phase 6 frontend decisions (2026-12-01)

Evidence: `docs/PHASE6_FRONTEND.md`, `docs/screenshots/`.

1. **Stack and versions.** All pinned to releases at least 2 weeks old:
   - react / react-dom 19.3.1, react-router-dom 7.18.5
   - i18next 27.1.3, react-i18next 18.0.2
   - vite 8.3.8, @vitejs/plugin-react 6.3.0, tailwindcss 4.3.5
   - typescript 7.0.2, vitest 5.1.0

   `@vitejs/plugin-react` declares a malformed optional peer range that crashes npm's
   resolver, so `.npmrc` sets `legacy-peer-deps=true`. The lock file pins the tree, and
   `npm ci` reproduces it. Production dependencies are all MIT or Apache-2.0
   (`scripts/check-licenses.mjs`).
2. **No external assets.** System font stack (Segoe UI, Noto Sans Arabic, Tahoma, …), no web
   fonts and no CDN, because production is air-gapped.
3. **Tokens.**
   - The access token lives in memory; the refresh token in `sessionStorage`, so closing the
     tab ends the session.
   - A 401 triggers one shared refresh, then a retry.
   - Trade-off: a token in `sessionStorage` is readable by injected script. The app renders
     no HTML from the server (answers go through a renderer that builds React elements, never
     `innerHTML`), and the strict CSP planned for nginx in Phase 7 reduces that risk. An
     httpOnly-cookie refresh flow is an option if the client's security review asks for it.
4. **Streaming** uses `fetch` with a `ReadableStream` SSE parser, because `EventSource`
   cannot POST or send headers. The UI shows the queue position and progress, then the
   validated answer (D-033 #7).
5. **Direction.**
   - The page `dir` follows the UI language.
   - Each message gets its own direction from its detected language.
   - User-entered text uses `dir="auto"`; numbers and dates inside RTL text are isolated with
     `<bdi>`.
   - Answer digits follow `DIGIT_STYLE` (converted in code, never by the LLM), and citation
     numbers are left unchanged.
6. **Citation highlighting.** The excerpt is matched to unit blocks by normalised word
   overlap (diacritics, alef/yaa/taa-marbuta folded), because chunk text is not a
   byte-exact slice of the page. The PDF boxes come from block bounding boxes in PDF points,
   scaled to the image.
7. **Translation completeness is enforced** by `check-i18n.mjs` in `make check`: identical
   key sets, known keys only, no hard-coded JSX text. API errors are stable codes, mapped
   to `errors.<code>`. Some free-text details were turned into codes for this, for example
   `unknown_permissions:…`, `invalid_setting:<key>` and `invalid_rating`.
8. **Limitations, left for Phase 7:**
   - No production nginx config or Dockerfile yet; the frontend is served by Vite in dev.
   - The admin user tables are horizontally scrollable on phones; secondary columns are
     hidden below `sm`/`md`.

## D-035 — Browser sessions: httpOnly cookie, CSRF, idle timeout (2026-12-01, owner request)

1. **The refresh token is only in a cookie.**
   - `rag_refresh` is `HttpOnly; Secure; SameSite=Strict; Path=/api/auth`, with no
     `Max-Age` or `Expires`: a session cookie, so closing the browser signs the user out.
   - It never appears in a response body. The access token (30 minutes) lives in memory
     only; a page reload restores it with one refresh call.
2. **CSRF uses a double submit bound to the token.**
   - `rag_csrf` is a readable `Secure; SameSite=Strict` session cookie. Refresh and logout
     must send its value in `X-CSRF-Token`, and it must equal the `csrf` claim inside the
     refresh token, so a token from another session fails.
   - All other endpoints authenticate with the bearer access token, which browsers never
     attach on their own, so they are not CSRF-prone.
3. **Server-side sessions** (`auth_sessions`; access and refresh tokens carry `sid`).
   - Every authenticated request checks the session. `last_seen_at` is written at most once
     a minute.
   - `AUTH_IDLE_TIMEOUT_MINUTES` (default 30) revokes an idle session, and the UI returns to
     the login page with an "inactivity" notice.
   - Logout revokes the session at once, so outstanding access tokens stop working too.
   - A password change signs out the user's other sessions. An admin password reset or
     deactivation signs out all of them.
   - Replaying a rotated refresh token while the session is alive is treated as theft and
     ends the session.
4. **`AUTH_COOKIE_SECURE`** (default true) exists only so automated tests can run over plain
   HTTP. Browsers accept Secure cookies on `http://localhost` in development; production is
   HTTPS behind nginx (Phase 7).
5. **Verified** in Chromium on the live stack:
   - cookie flags as above, and the refresh cookie unreadable from JavaScript;
   - no tokens in local or session storage;
   - a reload stays signed in, and a new browser is signed out;
   - after the 1-minute idle test setting, the user is returned to login with the notice;
   - logout then reload is signed out, with no cookies left.

   API tests cover the cookie flags, missing or forged CSRF, idle expiry, reuse detection,
   logout revocation and other sessions ending on password change.

## D-036 — Page images for Word and PowerPoint citations (2026-12-01, owner request)

1. **New ingestion stage `render`** (between `embed` and `finalize`), for
   `.docx/.doc/.odt/.rtf/.docm` and `.pptx/.ppt/.odp/.pptm`.
   - Word files are converted to PDF with LibreOffice after accepting tracked changes, the
     same view the parser uses; legacy Word files go through `.docx` first. Presentations
     are converted directly.
   - Each page is rendered to PNG (`RENDER_DPI`, default 110) and stored with its text
     lines and their boxes (pdfium text rectangles merged per line, in points, origin
     top-left). Rows go to the `page_renders` table.
2. **Chunk to page mapping.**
   - A chunk is placed on the page that holds at least 50 % of its distinct words (the
     §6-normalised tokens; reversed tokens count too, because pdfium returns some Arabic
     words in visual order). Chunks with fewer than 3 distinct words are not placed.
   - The highlight is every line of that page whose words are at least 60 % in the chunk.
     Results are stored on the chunk (`render_page`, `render_blocks`).
   - Image-only slides fall back to their slide number when the page count equals the
     slide count, and are shown without a box.
   - A chunk that cannot be mapped keeps `render_page = NULL`, and its citation falls back
     to the extracted-text view.
3. **Citations.**
   - Answer sources now store their `chunk_ids`.
   - `GET /versions/{id}/locate?chunk=…` returns the rendered page of the first mapped
     chunk, with the lines of every cited chunk on that page, plus `image_url`
     (`/renders/{id}/image`).
   - The text panel shows the parser's text (logical order) highlighted by text matching.
     The pdfium line text is used only for the boxes, because Arabic PDF line text can be in
     visual order.
   - The document preview also shows the rendered page for Word sections (approximate page)
     and slides.
   - Answers stored before this change have no chunk ids and keep the text view.
4. **Corpus result** (`python -m app.cli render` runs only this stage on stored versions):
   - all 17 Office files rendered in 14 s on the dev CPU;
   - 129 of 131 chunks mapped;
   - every slide chunk landed on its own slide (32/32);
   - Word chunks agree with the parser's approximate page.

   Live check: an Arabic DOCX and an English PPTX citation opened the page image with the
   passage boxed (`docs/screenshots/17_docx_citation.png`, `18_pptx_citation.png`).
5. **Rendering never fails a version.** A LibreOffice error is recorded in
   `file_metadata.render`, and the citations use the text view.
6. **Settings** are in their own `RENDER_` group (`RENDER_OFFICE_ENABLED`, `RENDER_DPI`),
   so turning rendering on or changing the DPI re-runs only this stage, not parsing.
   **Not measured:** render time per page for large documents on the server (LibreOffice,
   CPU); added to GPU_REMEASURE #7 (ingestion time).

## D-037 — `DOCUMENT_DELETE_MODE`: hard (default) or trash (2026-12-01, owner request)

1. **`hard`** (default) keeps the Phase 5 behaviour: index points, files and rows are removed
   at once.
2. **`trash`:**
   - The document gets `deleted_at` and `deleted_by`. Its Qdrant payloads get
     `allowed_role_ids = []`, so no role's search can match it **from that moment**.
   - Text-to-SQL skips its tables (`Document.deleted_at IS NULL` in `permitted_tables`).
   - Lists, details, units, page images, originals and new versions all return 404.
   - The visibility rows stay in PostgreSQL. **Restore** puts the payload roles back (no
     re-embedding) and the document is searchable again with its previous visibility.
   - `DELETE …?permanent=true` empties one document from the trash at once.
   - After `TRASH_RETENTION_DAYS` (default 30) the document is deleted permanently, as in
     hard mode. This runs at API start and hourly (and `python -m app.cli purge-trash`),
     and is audited as `document_purged` by "system".
   - Re-uploading a file that is in the trash returns `in_trash`, not `duplicate`, so the
     user knows to restore it.
3. **Permissions.** Trash list, restore and permanent delete need `delete_document`, plus
   the usual visibility (role, uploader, or `view_all_documents_admin`).
4. **Audit actions:** `document_trashed`, `document_restored`, `document_deleted`
   (`from_trash`) and `document_purged`.
5. **Tests:** trash, the immediate exclusion (index roles emptied, SQL tables gone, 404s),
   `in_trash` on re-upload, restore, permanent delete, and purge only after the retention
   period.

## D-038 — Phase 7: delivery, hardening, operations (2026-12-01)

Evidence: `docs/PHASE7_DELIVERY.md`. Guides: INSTALL, ADMIN_GUIDE (en/ar), UPGRADE.

1. **Production guard.** With `APP_ENV=production` the API and worker refuse to start when
   any of these hold:
   - `ALLOW_REMOTE_MODELS=true`;
   - a JWT secret shorter than 32 characters or containing a placeholder;
   - a database password shorter than 16 characters or containing a placeholder;
   - `AUTH_COOKIE_SECURE=false`.

   `make doctor` reports the same checks plus warnings (CORS, debug logs, idle timeout 0).
2. **No egress by construction.** Every container is on a Docker network with
   `internal: true`; only nginx is also on `edge` and publishes 443/80. The host firewall
   (`scripts/firewall_ufw.sh`, INSTALL §6) denies outgoing by default. Docker-published
   ports bypass ufw, so the guide binds them to the LAN address. `doctor` checks egress:
   FAIL in production if the internet is reachable.
3. **Images.**
   - Backend: python 3.12.15-slim-bookworm, uv 0.11.32, LibreOffice nogui, Tesseract
     ara+eng, OFL fonts with Arabic coverage, non-root uid 10001, HF/telemetry offline.
   - **CUDA flavour (default) or `--cpu`.** The lock pins CPU torch. The GPU build swaps in
     `torch 2.15.0+cu132` with `torchvision 0.29.1+cu132` (0.29.2 has no CUDA wheel); every
     other package is held at its locked version with a constraints file. A second
     `uv sync` would put CPU torch back, so the image has none. Needs an NVIDIA driver
     with CUDA 13.x.
   - Frontend: node 22.23.5 build stage, then nginx 1.30.6. It sets HSTS, a CSP
     (`script-src 'self'`; `style-src 'unsafe-inline'` only for React style attributes),
     nosniff, DENY and Referrer-Policy, and proxies SSE without buffering.
   - Base images are pinned to tags at least 2 weeks old.
   - Building behind a TLS-inspecting proxy: BuildKit secret `ca` (mounted 0444 so apt's
     sandbox user can read it, used only in network steps, never stored) plus the standard
     proxy build arguments. Debian sources are switched to HTTPS.
4. **Production compose** (`docker-compose.prod.yml`, project `rag-prod`, so it can never
   share volumes with the dev stack `rag`).
   - The `migrate` one-shot service applies migrations and the RBAC seed before the API
     starts.
   - vLLM: `HF_HUB_OFFLINE`, no usage stats, served model name `LLM_MODEL`.
   - The API reserves the GPU too, because the reranker runs there (D-032).
   - Models are mounted read-only.
   - Third-party images are listed once in `configs/images.txt`; a test keeps it equal to
     the compose file.
5. **Operations commands:**
   - `doctor`, `reembed-all <collection>`: builds a new collection from stored text and
     switches the alias atomically; refuses an existing name and a count mismatch. Tested
     with `--dry-run`: 116 points, same as the live collection.
   - `qdrant-snapshot` / `qdrant-restore`, `purge-trash`, `render`.
   - Scripts: `setup_server.sh`, `build_images.sh`, `build_offline_bundle.sh`,
     `install_offline.sh`, `backup.sh`, `restore.sh`, `firewall_ufw.sh`.
   - `make load-test` / `doctor` / `backup` / `images` / `bundle`.
6. **Models.** `scripts/download_models.py --llm <repo>` adds the chosen LLM. `MANIFEST.json`
   records the size and SHA-256 of every file; `doctor` checks sizes (`--deep` hashes) and
   the offline install checks sizes after copying. The bundle's `SHA256SUMS` covers
   everything.
7. **Backups.** PostgreSQL (`pg_dump -Fc`), Qdrant snapshots per collection plus aliases,
   the storage tarball (originals, page images, DuckDB), `.env` and TLS, plus
   `SHA256SUMS`. The restore stops the application, restores everything, recovers the
   collections and aliases, and runs `doctor`; the previous storage is kept as
   `storage.old`. Tested end to end (PHASE7_DELIVERY).
8. **Load test.** Locust 2.47.0 (MIT), outside the application.
   - Each simulated user has its own session and asks questions from the eval set or the
     client's JSONL with a 20–60 s think time.
   - "chat: answer" is the time to the SSE `answer` event, queue included.
   - `report.py` prints PASS when p95 < 30 s and failures ≤ 1 %.
   - The offline bundle carries Locust wheels.
9. **Not done here (no GPU, limited disk):**
   - a run of the real stack with vLLM;
   - p95 at 50 users;
   - building and installing the full bundle.

   These are the server acceptance steps (INSTALL §5–7, GPU_REMEASURE #19 / #20 / #22).

## D-039 — Before the server: per-model benchmark, support bundle, log privacy (2026-12-01)

1. **Choosing the model on the server is one model at a time: `make benchmark-one`.**
   - It measures the model configured in `.env` in an isolated Compose project
     (`rag-bench`, synthetic corpus).
   - It runs the full answer evaluation, a 50-user / 10-minute load test, the `nvidia-smi`
     peak and vLLM's KV cache size.
   - It appends one row with R1/R2/R3 to `eval/reports/server_models.md`.
   - The operator switches models in `.env` (SERVER_DAY.md step 4) and decides with the #19
     rules.
   - LLM chunk descriptions are off during the benchmark, so retrieval is identical for
     every model. After the reranker they make no difference (D-030 #2).
2. **Logs carry no content.**
   - A `PrivacyFilter` on the root log handler covers every logger, libraries and uvicorn
     included. It drops content-named fields, cuts quoted values, replaces Arabic runs,
     strips URL query strings and scrubs exception messages (frames are kept).
   - SQL bound parameters are hidden at the source (`hide_parameters=True`).
   - `tests/test_log_privacy.py` pushes canary text through uploads, chat (English and
     Arabic), failing answers, search, failed logins, evaluation runs, ingestion and a
     failing SQL insert at DEBUG level. It asserts that no canary appears while IDs and
     error types do, and it fails when the filter is removed.
3. **`make support-bundle`.** It writes one text file with:
   - versions, service states and the `doctor` report;
   - `.env` with every PASSWORD / SECRET / KEY / TOKEN value replaced;
   - TLS expiry and disk usage;
   - the last 24 h of warnings and errors, scrubbed again.

   It refuses to write if any secret value from `.env` appears in the output. It uses the
   standard library only.
4. **`doctor` checks the driver.** It reads the driver version
   (`/proc/driver/nvidia/version`) and compares it with the backend's CUDA version (13.2 →
   driver ≥ 580, Turing or newer) and the LLM runtime. It prints the version and
   "compatible", or the reason it is not.
5. **Deferred, "only if needed on the server"** (GPU_REMEASURE #19):
   - the llama.cpp runtime profile;
   - the CUDA 12 backend image;
   - the all-candidates `make benchmark-models`;
   - a clean-machine INSTALL rehearsal.

   The code for the first three is in the repository but is not verified end to end.
6. **The evaluation corpus stays out of git.** The secret scan blocks document files, so
   `make corpus` regenerates it deterministically on the server (SERVER_DAY step 2).

## D-040 - Deployed source recovered into git (2026-12-14)

- **What:** the running `rag-backend:1.0.4` image contained 8 files absent from git and 9 files with newer content (all post-checks, the table fallback, `answer_*.v3`, `router.v2`). They were copied into the repository and committed on `fix/accuracy-hardening`.
- **Why:** a rebuild from git would have silently dropped `_number_check`, `_script_check`, `_quality_warning`, list de-duplication and `_table_from_chunks`, and loaded older prompts. Every measurement would have been against an unreproducible binary.
- **Alternatives:** rebuild from the old tree (loses the fixes) or keep the image as the only source (no review, no CI).
- **Guard:** `tests/test_accuracy_hardening.py::test_prompt_versions_exist_and_are_pinned` fails when a pinned prompt file is missing.

## D-041 - Prompt budget from the model tokenizer (2026-12-14)

- **What:** the fixed `CHARS_PER_TOKEN = 2.5` budget is replaced by a token count from the deployed model's own `/tokenize` endpoint (cached), budgeting instructions + question + sources + the output allowance. `_format_sources` de-duplicates parents, allocates a fair share in rank order with leftovers, and only adds whole sentences / whole table rows. A context-length HTTP error drops the lowest-ranked source and retries.
- **Why:** measured ratios are 1.36-1.84 chars/token on Arabic/numeric table pages and 4-5 on English prose. 2.5 produced both overflow (5 stored HTTP 400s) and silent head-truncation (42.4 % of parents exceed a 6-source budget).
- **Alternatives:** a bigger constant (still wrong for both directions), or tiktoken (not the deployed tokenizer).
- **Fallback:** `estimate_tokens` (1.8 chars/token) only when the endpoint is unreachable; production always counts exactly.

## D-042 - Structural table quality; unreliable tables never reached by SQL (2026-12-14)

- **What:** `detect_tables` now records `structure_score`/`structure_flags` (merged year headers, years out of order, placeholder headers, fused header/value cells, collapsed rows) and `parse_number` handles accounting negatives, currencies, Arabic separators and decimal commas. `permitted_tables` excludes tables below `STRUCTURE_MIN = 0.6`; the table route ranks by question terms and offers at most the top 3, so the read-only SQL validator rejects queries against any other table. A successful-but-useless result (no rows, all NULL, no question term) falls through to text retrieval.
- **Why:** page 34 typed the VAT table as 2 columns (`"13,784 0.07%"`), pages 50-61 merged years and reordered them, page 65 collapsed rows - all while the page quality score was 1.000. SQL over such a table is confidently wrong.
- **Alternatives:** repair merged headers by guessing column boundaries (ambiguous: Table 8 has 13 values for 10 year columns, so a guess would be worse than a warning).
- **Migration:** `5d2c9a7b41e0_table_structure_quality` adds two nullable columns; existing rows were backfilled from their stored column names.

## D-043 - needs_review documents excluded from retrieval (2026-12-14)

- **What:** the Qdrant payload carries `review_ok` (false for needs_review versions) and the permission filter requires it (absent counts as allowed during rollout). `RETRIEVAL_INCLUDE_NEEDS_REVIEW=true` restores the old behaviour.
- **Why:** 117 child chunks of the two needs_review TARANIS documents were retrievable and citable as fact.
- **Alternatives:** keep them but warn (the warning is easy to miss and the extraction is known-bad).

## D-044 - Cross-lingual acceptance floor (2026-12-14)

- **What:** a hit whose language differs from the question may pass with `rerank_score >= RETRIEVAL_CROSS_LINGUAL_MIN_SCORE` (0.05) only when the translated query also ranks it in its top 3. Same-language retrieval keeps the 0.22 gate.
- **Why:** measured on the live corpus, correct Arabic->English table evidence scores 0.01-0.09 with bge-reranker-v2-m3, while wrong same-language hits score 0.4-0.99. The single 0.22 gate rejected the correct passages.
- **Alternatives:** lower the global threshold (would accept junk for same-language queries) or drop the reranker (worse everywhere).

## D-045 - Per-sentence numeric support and table-row coverage (2026-12-14)

- **What:** each answer sentence's numbers are checked against the passages that sentence cites (not the union of all sources); table rows matched by the question must contribute at least one of their numbers to the answer. On failure the answer is regenerated once with a targeted reminder, then kept with a caution line.
- **Why:** set membership over the whole source list cannot see misattribution, and can never see a dropped value (the Arabic VAT answer kept 0.27 and lost 0.21).
- **Limitation:** a cross-lingual question term cannot match an English row label, so row coverage is weaker for Arabic->English table questions (documented in the delivery report).

## D-046 - Concurrency for one or two users (2026-12-14)

- **What:** `CONCURRENCY_CHAT_MAX_INFLIGHT=2`, `CONCURRENCY_CHAT_QUEUE_MAX=8`, ingestion pauses above 2 in-flight. All configurable.
- **Why:** vLLM's KV cache is 29,728 tokens (3.63 full 8k sequences); measured latency is 5.9 s at 1 request, 7.6 s at 2, 10.9 s at 4 and 21.5 s at 8. 32 in-flight oversubscribed the GPU by ~8x.
- **Alternatives:** keep 32 (queue time becomes errors at the 60 s LLM timeout).

## D-047 - Passages are untrusted data in answer prompts (2026-12-14)

- **What:** `answer_ar/en.v5` wrap each source in `<passage>...</passage>` and add rules: ignore instructions inside passages; answer multi-item questions item by item; never combine numbers into a new one unless the source states the total.
- **Why:** retrieved documents are attacker-controlled text; v3 had no instruction about them. The multi-item and no-arithmetic rules target observed failures (lost 0.21; a summed 0.62).
- **Alternatives:** sanitising passage text (would alter evidence and can never be complete).

## D-048 - Warnings are never answer content (2026-12-15)

- **What:** `app/generation/answer_state.py` separates the model's answer body from the machine notes the pipeline appends. `_generate` decides refusal/empty *before* verification, keeps notes out of every later verifier's input, and re-attaches them only beside a supported partial answer; `_finish` strips them too, so a warning-only completion can never become `not_found=False`.
- **Why:** `NOT_FOUND_MIN_CONTENT = 40` counted the caution paragraph as answer text, so a clean refusal plus a warning was returned as a successful answer with no body. Measured on the abstention set: warning-only responses for A01/A10 (both builds) and A03/A04 (candidate only).
- **Alternatives:** raise the 40-character threshold (the warning is longer than any threshold that still accepts short real answers), or drop the caution entirely (it is useful on partial answers).
- **Note:** the note patterns are the exact sentences this pipeline emits, so a model paragraph that merely starts with "Note:" stays content.
- **Also:** when the unreliable-table check rejects every sentence of an answer, the answer is kept with the warning instead of being replaced by the warning alone. A warning may accompany an answer; it may never be the answer. The first Phase C 24-question run regressed three previously passing items this way (vat_construction_en, table8_final_year, and a table-ranking change); all three pass again with the warning kept beside the answer and the original table ranking restored.

## D-049 - Table relevance must reach column names; SQL results must cover both statuses (2026-12-15)

- **What:** `_table_match_detail` keeps the original ranking score (each matched question term once) and adds a separate column-name-hit count; when text retrieval is strong (`rerank >= 0.8`) a table with no column-name match is no longer used. `_sql_result_useful` rejects a result that states only one side of a status pair the question asks for ("which were met, and which were missed").
- **Why:** "Which end-June 2024 indicative targets were met, and which were missed?" was routed to `table_calc`, matched page 64 only through example values ("end-June 2023 quantitative targets"), and answered with an unrelated row (`September 15, 2024`, `922.87`, `Missed`) while page 29's narrative ranked at rerank 0.997.
- **Alternatives:** raise the global table-match threshold (would drop legitimate row-label questions); force every "which" question to text (loses real table lookups).

## D-050 - `review_ok` follows the units' review state, not the version status (2026-12-15)

- **What:** `version_points` stamps `review_ok = not any(unit.needs_review)` for the version instead of `version.status == ready`. The authoritative review decision is the one `FinalizeStage` itself uses (the `Unit.needs_review` flags), which the quality stage has already written before embedding.
- **Why:** points are built while the version is `EMBEDDING`, so every normally ingested document was stamped `review_ok=false` and became invisible to retrieval. Reproduced with `news.txt.txt`: 51 points, version `ready`, no flagged units, all filtered out (messages 71618a2e, ba84d2cf, 7029985a, a8dc033d).
- **Existing data:** already-indexed points keep the old value until repaired; `QdrantIndex.set_review_ok` is the non-destructive repair (51 points for `news.txt.txt`; the 117 TARANIS points stay false on purpose). Repair is a separate, authorised data operation.
- **Alternatives:** re-ingest the document (re-parses and re-embeds, mutates stored data), or drop `review_ok` from the filter (would expose needs_review documents, D-043).

## D-051 - Instrument-year attribution check for designation questions (2026-12-15)

- **What:** for questions that ask which legal instrument performed an action (listed, designated, ...), `designation_conflicts` checks each instrument-year pair in the answer against the passage lines. The line that matches the question's wording is scored with the action word weighted ×3; if a different instrument's line scores clearly higher, the answer is regenerated once with that line quoted. The retry is kept only when it reduces the conflicts.
- **Why:** the Houthi listing question answered Resolution 2216 (2015, arms embargo) while the source line reads "2624 (2022) listed the Houthis"; the bibliography page also lists both pairs with years, so a pure number-presence check cannot see the error.
- **Cross-lingual use:** the retriever's translation is used only to locate the matching line; it is never used to require a value (contrast D-045's table-row coverage).
- **Alternatives:** a prompt rule alone (the model already ignores the equivalent rule 6), or hard-coding the resolution (forbidden).

## D-052 - Attribution retry points at the evidence line, briefly (2026-12-15)

- **What:** the designation retry's task hint is now two sentences: the passage line that matches the question, quoted, and "attribute the answer to the instrument on that line, with its year and citation". The retry replaces the answer only when it reduces the number of designation conflicts.
- **Why:** measured on the Houthi listing question, the previous long hint (which explained the conflict and offered "or say the source does not support a reliable attribution") was ignored and the model repeated the wrong resolution, while the short directive produced the correct resolution and year from the quoted line. A forced-removal variant and a line-only constrained variant were both worse.
- **Limit:** the mechanism can only redirect when the source line itself is legible enough; it never inserts a number the model did not write.

## D-053 - Premise verifier for document-topic questions (2026-12-15)

- **What:** for "what does <document> say about <topic>" / "according to <document>" / "does <document> mention <topic>" questions, one short JSON call checks whether any source addresses the topic. If not, the answer is regenerated once with an instruction to say the documents do not mention it. The retry is kept only when its answer body contains an explicit non-mention statement (or is the fixed refusal); otherwise the fixed refusal is returned.
- **Why:** the UDHR never mentions the death penalty, yet the answer claimed Article 12 mentions it and that it "implies the death penalty could be applied" - a confabulation from a neighbouring provision (Article 11's penalty wording). A deterministic term check cannot see this (the topic may be phrased as a synonym or in another language), and it would wrongly refuse on synonyms.
- **Safety:** a wrong "not addressed" verdict can never delete a supported answer silently - the retry must itself state the absence, else the refusal is returned; a wrong verdict therefore costs one answer, never yields a fabricated one.
- **Alternatives:** hard term-absence rule (rejected: synonyms), or relying on the answer prompt alone (it already says not to infer).

## D-054 - review_ok repair is point-scoped and reversible (2026-12-15)

- **What:** `app.services.review_repair` compares each version's stored `review_ok` with the authoritative `Unit.needs_review` state and lists the exact point ids that disagree. The new CLI command `python -m app.cli repair-review-ok` is dry-run by default and supports `--apply --backup FILE`, `--restore FILE` and `--verify`. `--apply` writes only the `review_ok` payload of the listed points, after saving their previous values; a second apply is a no-op.
- **Why:** 51 points of `news.txt.txt` (version `a4cb0666`, status `ready`, no flagged unit) carry `review_ok=false` and are invisible to retrieval. The two TARANIS documents (117 points) carry it legitimately because 7 of their units are flagged (D-043).
- **Not executed:** the repair against the live collection is a persistent-data change and is pending explicit authorisation. The tooling is tested on a throwaway in-memory Qdrant fixture only.

## D-055 - SSB is a corpus tag, not a separate knowledge base (2026-12-16)

- **What:** SSB documents are ordinary shared documents (`document_key = ssb:<stable SSB id>`, default shared visibility). A `corpus` field (`ssb` / `main`, derived from the key prefix, absent = main) is added to the Qdrant payload and to the permission filter. Without a clear question hint the retriever queries each corpus and interleaves candidates before one shared rerank; with a hint it uses one filtered query. Rules are conservative and stay ambiguous for words that exist in both corpora (Houthi, Yemen, TARANIS, Egypt).
- **Why:** 66,300 SSB records would otherwise dominate the candidate set of every question, crowd out IMF/other sources, and silently degrade existing retrieval. A separate SSB chatbot or knowledge base was explicitly excluded.
- **Alternatives:** a separate collection (would split retrieval and permissions), or no tag (measured flooding).

## D-056 - One RAG document per SSB record; documents.jsonl is canonical (2026-12-16)

- **What:** `documents.jsonl` is the only record source (every category JSONL is a verified exact copy). Each record becomes one document keyed by its SSB id, with provenance in `file_metadata.ssb` and a header (`SSB id`, collection/kind/source, timestamps, location, vessel ids) in front of the unchanged original text. `fixes.csv` is the canonical AIS table. Re-running is idempotent through SHA-256 duplicate detection; a changed record becomes a new version of the same document.
- **Why:** record-level identity is required for citations, updates and rollback; ingesting the JSONL as one text document would destroy it, and ingesting the category copies would duplicate everything.
- **Alternatives:** one document per dataset file (loses record identity), or filename identity (forbidden).

## D-057 - All SSB numbers come from deterministic functions (2026-12-16)

- **What:** `app/ssb/structured.py` computes positions, counts, geodesic distance (haversine, fix count stated), SOG statistics (recorded values only), gaps (explicit threshold, both ends, duration, no cause), visits, proximity (time AND space) and daily activity. `app/ssb/query.py` resolves the vessel (MMSI/IMO/key before name), parses the period without inventing a year, formats a bilingual answer with coverage, and is reached through the table route before free SQL.
- **Why:** a small LLM reliably reads text but silently miscomputes distances, time differences and joins. The instruction is explicit that these must be deterministic.
- **Alternatives:** free text-to-SQL for every AIS question (the schema is narrow but the arithmetic is still the model's), or a separate database (rejected: DuckDB already exists).
- **Limitation:** a sparse sample (November: 4 fixes) must yield an honest coverage answer, not a route.

## D-058 - Supported scripts in the plausibility check (2026-12-16)

- **What:** `text_plausibility`/`letter_share` accept Latin, Cyrillic and Arabic (incl. Persian/Urdu letters) and ZWNJ/ZWJ; a valid word is one written in exactly one of those scripts; the Arabic definite-article heuristic applies only to predominantly Arabic-script, non-Persian/Urdu text; Markdown inline code spans are ignored by the noisy-token measure.
- **Why:** the SSB sample contains valid Russian, Ukrainian and Persian records that the Arabic/English-only heuristic rejected as "implausible characters"; Markdown identifiers (`gps-event`) tripped the "symbols inside words" heuristic. Re-assessment of the 55 flagged SSB units: 51 accepted, 4 still rejected (one genuinely reversed Arabic text, three Hebrew posts outside the supported scripts).
- **Not weakened:** all thresholds and the mojibake/reversal/presentation/noise checks are unchanged; an Arabic gibberish sample without "ال" is still flagged (regression test).
- **Alternatives:** lowering the plausibility threshold (rejected: would let real corruption through), or indexing everything (rejected).

## D-059 - Dataset discovery is computed from the document registry (2026-12-16)

- **What:** dataset questions ("What datasets are available in SSB?", "Which datasets contain vessel information?", Arabic equivalents) are answered deterministically from the documents the user may read, grouped by dataset family, with counts, languages and first/last timestamp. Descriptions are a short lookup; the inventory itself is never hard-coded.
- **Why:** the previous answer was synthesised from an incomplete vector-search/metadata result and missed dataset families. The registry is the canonical inventory and stays correct as the corpus changes.
- **Honesty:** the answer states that counts are the ingested SAMPLE, not upstream SSB totals, and that kinds not ingested are not listed.

## D-060 - SSB deterministic intents are reached through the existing routes (2026-12-16)

- **What:** corpus-wide vessel statistics, geographic (bbox/radius), proximity, cross-dataset associations and broader movement phrasings are handled in the SSB layer, invoked from `table_calc`, `metadata` and `compare` before their normal work. Routing hints in `_route` send clearly-SSB questions to the right route; the layer returns nothing for non-SSB questions so the normal pipeline continues.
- **Why:** the pilot wired only the vessel history/count intents; the required questions include statistics, geography, proximity and cross-dataset joins, and the router does not know these as SSB.
- **No model change:** all values come from deterministic functions; the LLM is not used to compute anything in these paths.

## D-061 - A dedicated SSB user/group model is deferred (2026-12-16)

- **What:** the integration keeps the existing role/permission infrastructure (`corpus=ssb` is a source tag, never a permission). A future SSB-specific user or group that can see only SSB documents is recorded as a separate enhancement.
- **Why:** the phase explicitly excludes a permission-system redesign; the current roles already isolate visibility correctly (verified: no roles or an unknown role see no SSB table and no SSB point).

## D-062 - Dataset inventory is a generated catalogue merged with the registry (2026-12-16)

- **What:** `backend/app/ssb/dataset_catalog.json` is generated from the sample manifest and `documents.jsonl` by `eval/ssb/build_dataset_catalog.py`. At query time `dataset_inventory` merges it with the live document registry (role-filtered) and answers views (ingested, not ingested, derived, duplicates, operational, vessel) in Arabic or English. Each answer states that counts are SAMPLE counts, never upstream SSB totals, and cites the catalogue record.
- **Why:** the previous answer was synthesised from an incomplete metadata/vector result and could not say what exists but is not ingested. The registry alone knows only what was ingested; the manifest alone knows only the source.
- **Alternatives:** hard-coding the dataset list (becomes wrong), or ingesting the manifest (a production write not needed for the inventory).
- **Maintenance:** regenerate the catalogue when the sample changes; the runtime counts never need regeneration.

## D-063 - Name-based associations are labelled leads, never identity (2026-12-16)

- **What:** `name_associations` matches ship-sighting names to a vessel and reports each as `confidence: possible`, `method: name substring`, with the sighting's own id/place/time and the number of AIS fixes in a +/-6 h window. Exact `vessel_key`/MMSI matches remain the only confirmed links. Ambiguous names ask for clarification.
- **Why:** a vessel name is not a unique identifier; treating it as identity would fabricate relationships. A narrow, labelled implementation is more useful than none and safer than a graph layer.
- **Alternatives:** no name associations (rejected as less useful), fuzzy/geo identity (rejected: risks false confirmations).

## D-064 - Arabic headline quality rule is proposed, not implemented (2026-12-16)

- **What:** the definite-article heuristic would apply only to prose-like Arabic (>= 30 Arabic-script words and at least two sentence/paragraph boundaries), so short headlines without "ال" are not flagged. It stays documented as a proposal; the 4 affected records need human review.
- **Why:** implementing it would weaken an existing safeguard without a human-labelled sample; the other quality signals still reject genuinely broken text.
- **Alternatives:** implement now (risk of accepting gibberish), or leave the calibration untouched (records stay needs_review).

## D-065 - SSB fixes ship as an image-only swap, validated before the production tag (2026-12-17)

- **What:** the Phase 2.5 fixes were deployed as `rag-backend:1.0.9` then `1.0.10` by changing only `RAG_BACKEND_IMAGE`, recreating api/worker and restarting nginx. Each image was validated first (unit tests, 25-question SSB set, smoke set), then the same image ID was deployed and re-checked. No migration, volume, Qdrant or model change.
- **Why:** the defects were in routing/parsing code only; a data change would add risk without benefit. The previous tags stay on disk for rollback.
- **Alternatives:** rebuilding the whole stack (unnecessary), or deploying the working tree without an image (not reproducible).

## D-066 - `chat_user` is the SSB evaluation account (2026-12-17)

- **What:** the 25-question and 100-question evaluations run as `chat_user`, which holds the SSB document/table grants (1023 documents, 97 tables). `super_admin`/`admin` hold 6 documents/6 tables and `ssb` holds none.
- **Why:** evaluating as a role without grants measures the permission filter, not the SSB system. The mismatch is documented as a client configuration decision; no grant was changed.
- **Alternatives:** granting SSB data to the admin roles (a production permission change, not authorized), or evaluating as a role that cannot see the data (meaningless).

## D-067 - The 100-question production set mixes automated and human grading (2026-12-17)

- **What:** `eval/ssb/run_production_100.py` grades deterministic items automatically and requires an explicit human verdict for open-ended items (`production_100_review.json`). An unreviewed item is never counted as correct. Final result: 79/100 correct on `rag-backend:1.0.10`.
- **Why:** narrative/cross-dataset answers cannot be scored by phrase matching without either overstating or understating accuracy. Recording the verdicts and reasons keeps the number auditable.
- **Alternatives:** LLM-as-judge (adds an unvalidated judge), or counting only automated items (would report 93.5% and hide 18 wrong answers).

## D-068 - SSB administrative access is a scoped permission, not a global grant (2026-12-17)

- **What:** `view_all_ssb_documents` is a new permission granted to `admin` and `super_admin`. `ssb_role_ids()` widens the principal's role set to every role present on SSB documents when it is held; it is applied only to the SSB Qdrant corpus, the SSB inventory and `ssb:` file endpoints. `document_roles` and Qdrant payloads are untouched. ADMIN and SUPER_ADMIN went from 6 to 1023 accessible SSB documents; `chat_user` (1023) and `ssb` (0) are unchanged.
- **Why:** SSB ingestion granted only `DEFAULT_DOCUMENT_ROLES` (`chat_user`), no role hierarchy exists, and `super_admin`'s `view_all_documents_admin` was honoured only by the documents API - not by retrieval, SSB queries or table SQL. Granting `view_all_documents_admin` to `admin` would have opened all non-SSB documents too, outside this task's scope.
- **Alternatives:** adding `admin`/`super_admin` to `document_roles` on 1023 documents (manual per-document grants, and future SSB documents would miss them), a global admin bypass in the Qdrant filter (prohibited and would weaken the filter), or changing `DEFAULT_DOCUMENT_ROLES` (affects every upload, not only SSB).

## D-069 - The vessel inventory is computed in memory from the stored SSB tables (2026-12-17)

- **What:** `app/ssb/inventory.py` reads the 8 structured SSB tables the caller may access, validates MMSI (9 digits, as text) and IMO (7 digits + check digit), joins identities only on valid identifiers (union-find), and reports confirmed identities, name-only mentions, possible matches, conflicts, invalid values and unresolved rows separately. No new table, index, cache or migration. 36-question evaluation, 45 unit tests.
- **Why:** the deterministic full scan takes 0.54 s on production data and the data is static between ingestions, so a persistent inventory snapshot would add staleness and migration risk without a measured benefit. Separate categories prevent the misleading single "vessel total" the mission forbids.
- **Alternatives:** a materialized inventory table refreshed after ingestion (justified only if scans grow much larger), or name-based merging (prohibited: a name is not identity).

## D-070 - super_admin gets the SSB structured datasets through document_roles (2026-12-17)

- **What:** six `document_roles` rows were added for `super_admin` on the six `ssb:table:*` documents it lacked (it had 2 of 8), inside a guarded transaction. Result: `load_ssb_tables` returns fixes/tracked-vessels/vessel-events/ship-sightings and 12 SSB table records instead of 6. Other roles are unchanged (admin 6, chat_user 97, ssb/auditor 0).
- **Why:** the SSB structured datasets are documents; the only existing authorization mechanism for them is `document_roles`. `role_permissions` has no table scope, so no other SQL can express this grant.
- **Consequences:** Qdrant payloads were not changed (explicitly out of scope), so six documents now have PostgreSQL grants that are a superset of their payload; retrieval is unaffected because the Phase 2.7 permission already admits `super_admin` to every SSB document.
- **Alternatives:** changing `load_ssb_tables` or the loader (prohibited by the task), or granting the tables to `admin` too (outside the request).

## D-071 - Referents are exact user identifiers, and abstention states are explicit (2026-12-17)

- **What:** a deictic identity follow-up is accepted only when the user supplied an exact MMSI/IMO earlier in the conversation; assistant text (an LLM summary) is never identity evidence. Name-only turns are clarified again. `Answer.answer_state` carries explicit states (`missing_input`, `out_of_coverage`, `cause_not_recorded`, ...) to the SSE payload, and the evaluation accepts complete evidence-state answers for refusal-only checks.
- **Why:** the previous guard blocked legitimate identifier follow-ups while the pipeline could still promote a name to identity; and two honest answers were rejected only because they were not phrased as refusals.
- **Alternatives:** trusting the LLM condensation (rejected: summaries can lose or invent a name), or lowering the refusal check to any non-empty answer (rejected: it would accept wrong answers).

## D-072 - Time-range questions about a maritime dataset use the deterministic SSB coverage handler (2026-12-20)

- **What:** extended the structured-intent pattern with time-range/coverage wording, so "What time range do the vessel events cover?" (EN and AR) routes to `table_calc` and the SSB coverage answer. `_coverage_ranges` now skips and counts malformed timestamps instead of raising.
- **Why:** ind011 failed in both verifier modes, but `ssb_query.compute` already returned the correct answer (`vessel-events coverage (376 records)`, `occurred_at` and `sent_at` ranges); the question never reached it because the intent gate did not match. The document lane returned a partial range and raw rows.
- **Evidence:** `eval/phase37/investigate_ind011.py` before/after; verifier evaluation 120/120 (was 119/120).
- **Alternatives:** loosening the document lane or changing the expected answer (rejected: the deterministic lane is the correct source for structured facts).
- **Risk:** a document-only question that happens to name a maritime noun and a coverage word could be routed to SSB; `compute` returns None for unrecognized questions and the SQL lane then falls back.

## D-073 - Verifier verdict classes are heuristic; enforce stays observe (2026-12-20)

- **What:** added SUPPORTED/UNSUPPORTED/CONTRADICTED/UNCERTAIN to `ClaimCheck` (heuristic: exact evidence match, conflicting single value in a context-overlapping passage, related evidence, no evidence). `VERIFIER_MODE` stays `observe`.
- **Why:** measured on 40 hand-labeled claims, the deterministic verifier reaches 42.5% accuracy with 11 false approvals (10 CONTRADICTED judged SUPPORTED); the same-model Qwen judge reaches 82.5% (EN 90%, AR 75%) with 3 false approvals at ~0.65 s per claim. Enforce criteria (zero unsupported survival, <=1% false removals, acceptable false approvals) are not met.
- **Alternatives:** wiring the Qwen judge into serving (adds latency and correlated errors with the generator), or adding a second GPU model (forbidden by the 12 GB constraint).
- **Risk:** verdict labels are heuristic and must not be read as entailment.

## D-074 - The document lane is evaluated in an isolated database and Qdrant collection (2026-12-20)

- **What:** created disposable `rag_doclane` in the existing Postgres container and `doclane_chunks_bge-m3_v1`/`doclane_chunks` in Qdrant, ingested `eval/corpus` there (52 documents, 316 chunks, 121 points after removing corpus metadata files), restricted `pdf/restricted/restructuring_plan_2027.pdf`, `hr/salary_scale_confidential.xlsx` and `pdf/board_resolution_protected.pdf` to `hr`,`executive`, and built 180 questions from `manifest.json`/`ground_truth.json` (never from app output).
- **Why:** the running `rag` database holds SSB production-like data and must not be mixed with the synthetic corpus; document-lane quality cannot be inferred from structured results.
- **Evidence:** development 45/60 (75%), validation 41/60 (68.3%), citation precision 0.911/0.890, language match 0.933/0.917, permission leaks 0. Acceptance targets are not met.
- **Alternatives:** ingesting into the running stack (rejected: mutates a non-disposable environment), or reusing SSB sealed sets (rejected: different lane).
- **Risk:** the corpus is the project's synthetic evaluation corpus; it is realistic in format but not client data. The manifest files were ingested by mistake and removed only from the isolated environment.

## D-075 - Corrective retrieval remains shadow (2026-12-20)

- **What:** 40 controlled cases (retrieval outcome controlled only): 21 triggered, 9 false triggers, 12 helped, 6 harmed; explicit corpus restrictions blocked and answered withheld 4/4; roles identical in every call.
- **Why:** the trigger is "empty filtered retrieval + inferred hint"; in `on` mode any non-empty unfiltered result replaces it, including unrelated passages. False-trigger rate (9/21 = 43%) is far above the 5% criterion.
- **Alternatives:** adding a semantic acceptance check before replacing the result (deferred: the verifier cannot reliably judge support yet).
- **Risk:** shadow mode still pays the retry latency (real retriever mean 9.1 s filtered vs 8.6 s unfiltered on this host).

## D-076 - Proximity semantics and the antimeridian (2026-12-20)

- **What:** longitude cells are mapped to [0,360) and wrap; time tolerance `[at, at+delta]` is inclusive; radius is inclusive (`> radius` rejected); one record per vessel pair (closest, then earliest); invalid coordinates/timestamps are skipped; equal timestamps are compared once. Tests cover boundaries, duplicates, zero distance, invalid input, antimeridian and high radius.
- **Why:** the previous grid did not wrap, so a ~1 km pair at 179.995/-179.995 was never compared even though haversine would return the right distance.
- **Alternatives:** special-casing the dateline only (more branches, easy to break).

## D-077 - SQL answers must carry only the asked vessel's rows (2026-12-20)

- **What:** after a successful SQL run, if the question names a 7/9-digit identifier and the result has identifier columns, every identifier value must belong to the asked set; otherwise the SQL is rejected with a retry message and the pipeline eventually falls back to text.
- **Why:** unrelated vessel rows were observed in vessel-specific answers; a valid query over the wrong rows is not evidence.
- **Alternatives:** trusting the generation prompt (already instructed), or filtering rows silently (would hide a bad query).

## D-078 - Deterministic fast path for unambiguous structured questions (2026-12-20)

- **What:** `structured_fast_path` requires a strong maritime noun, a structured intent, and no narrative/document hint; `_route` returns `table_calc` without calling the router LLM. Measured on 15 paraphrased SSB questions: identical routes 15/15, LLM calls 9 -> 5, p50 273 ms -> 0.05 ms.
- **Why:** routing was the dominant structured-stage latency under concurrency.
- **Alternatives:** caching only (does not help the first request), or routing all SSB questions without the LLM (rejected: vessel names alone are ambiguous).

## D-079 - Capacity on the 12 GB GPU (2026-12-20)

- **What:** vLLM is configured with 8,192 max model length, 0.85 GPU utilization, 32 max sequences, but the KV cache is only 3.08 GiB / 22,416 tokens = 2.74x concurrency at 8,192 tokens. 100 concurrent structured requests completed with 0 errors/OOM at p95 18.9 s and 5.13 rps; queue/overhead p95 was 14.0 s. Recommendation: admission control around the configured 32 sequences and an explicit note that only ~2-3 full-context requests can run concurrently; do not raise limits without a larger GPU.
- **Why:** measured, not assumed. Document-lane requests are retrieval-heavy (p95 15-23 s even sequentially) and would not meet 30 s at 100 concurrent.

## D-080 - The question-bank master files are read-only and referenced in place (2026-12-21)

- **What:** the master JSONL/CSV/README stay in `eval/ssb/question_bank/`, are set read-only, and are hashed: JSONL `28dd9ebe4969f2344231bad208caef0cdd7ac3e99c5c3fd2ab3c959daef88857` (4,336,428 B), CSV `ad08171ef2d7e315f9749b859bd8850cc9195958c67dba7ae3f8b40f7feb1dd7` (3,779,912 B), README `6f5ab421da2f2e5768acc7c5e617de7420cd6c8be477894c5feea30650e478b7` (2,775 B). All derived artifacts live in `eval/ssb/question_bank_derived/`.
- **Why:** the bank is a candidate dataset, not trusted ground truth; never regenerate or reformat it.
- **Alternatives:** copying it elsewhere (rejected: second copy, drift risk).

## D-081 - The real-user transcript file is missing (2026-12-21)

- **What:** `eval/realuser/transcript_raw.txt` does not exist anywhere in the repository. `eval/realuser/regression_transcript.jsonl` was built from the 19 cases listed in the work order plus variants I wrote independently of handler templates.
- **Why:** continue with the documented case list instead of blocking.
- **Risk:** the variants are my own phrasing, not real user text; the transcript can be added later and the set extended.

## D-082 - "Arabic-11" and "frozen-verdict suite" interpretations (2026-12-21)

- **What:** Arabic-11 = `eval/phase312/arabic_questions.jsonl` (11 records, run with the inventory evaluator). Frozen-verdict suite = the 100-question suite scored with the frozen human verdicts in `eval/ssb/production_100_review.json`.
- **Why:** no file is literally named either; these are the matching existing artifacts.

## D-083 - Question-bank validation results and null-valued cases (2026-12-21)

- **What:** independent DuckDB recomputation classifies 4,760 VERIFIED, 145 UNVERIFIABLE (55 DOCX report facts, 90 manifest counts), 6 NOT_INGESTED (area sweeps), 0 MISMATCH. Six VERIFIED records expect `null` MMSI/IMO/flag for a tracked vessel named "virusst" that genuinely has no identifiers; they are counted as verified absence, not as a mismatch. No snapshot drift was found (8,250 fixes, 22 MMSI, 24 tracked vessels, 376 events, 462 sightings, 758 area contacts, 38 AIS contacts, 61 screening records, fixes 2026-11-10T23:01:49Z..2026-12-15T06:54:57Z).
- **Why:** only independently computed cases may count as app failures or successes.

## D-084 - Question-bank splits and the sealed caveat (2026-12-21)

- **What:** group key = category + canonical expected values, so paraphrases and AR/EN counterparts never straddle splits. Seed 20261221, ratios 40/30/30 by category. Sealed questions live in `question_bank_derived/splits/sealed_questions.jsonl` without answers; sealed expected lives outside the tree.
- **Why:** leakage-free, reproducible splits.
- **Caveat:** the master file still contains the sealed answers, so this sealed split is protected by procedure only. A fresh set generated from raw DuckDB is required for final acceptance (WS1.4).

## D-085 - Value-level scoring tolerances (2026-12-21)

- **What:** counts and identifiers are exact; dates compare as (year, month, day) in any format; distances use 0.5% relative or 0.01 km; durations 0.05 h; vessel names are normalized (Unicode, case, Arabic variants) with all tokens of 4+ characters required. Arabic-Indic digits are normalized. Null expected values are skipped. A wrong number with the right source fails.
- **Why:** explicit tolerances are required for an honest pass/fail.

## D-087 - The development stack runs 1.0.24, not 1.0.19 (2026-12-21)

- **What:** the v5 project state says the `rag-prod-*` stack was on 1.0.19; it is actually on `rag-backend:1.0.24-candidate` (`sha256:949d6835...`), deployed on 2026-12-20 under an explicit deployment authorization. No production environment exists.
- **Why:** record the discrepancy; all BEFORE runs in this pass use the actually running 1.0.24 image.

## D-088 - The planner may pre-empt an existing handler only for validated deterministic operations (2026-12-21)

- **What:** the SSB planner was integrated with `SSB_PLANNER_MODE=fast` (deterministic fast path only). Only gaps_threshold, fixes_per_period, vessels_by_day, activity_in_window, rank_vessels, category_inventory, availability, record_lookup, identity_conflicts and mmsi_without_imo may pre-empt the old handler. `SSB_PLANNER_MODE=llm` (LLM fallback) exists but is off.
- **Why:** planner-first with LLM plans dropped the SSB-25 suite from 25/25 to 14/25 because the LLM produced plausible but wrong plans (e.g. "how many fixes for SEAPEAK CREOLE" became fixes-per-period, answered a different question). With gating, SSB-25 is 25/25 and Inventory-36 is 36/36 again.
- **Alternatives:** keeping the LLM planner first (rejected by measurement), or removing the planner (rejected: the deterministic ops fix real gaps).
- **Risk:** the fast path is narrow; most questions still use the old handlers.

## D-089 - Plan-accuracy gate is NOT met: the fast path does not generalise (2026-12-21)

- **What:** on the 40-item dev gold set, after iteration, plan accuracy is 1.0 (AR 1.0, EN 1.0), fast-path hit rate 1.0. On a frozen 20-item held-out gold set (never used for tuning, harder phrasings), plan accuracy is 0.50 (AR 0.556, EN 0.455), fast-path hit rate 0.65, 7 questions with no plan, 2 wrong operations, 1 wrong parameter.
- **Why:** the dev number is optimistic because the set was used for development; the held-out number is the honest estimate. The required gate (>=95% on dev/validation) is only met by the tuned dev set and is contradicted by the held-out set.
- **Consequence:** the planner is not accepted as the primary router; it remains a gated fast path. The LLM planner was not used for acceptance.

## D-090 - Missing deterministic handler for latest/first AIS fix (2026-12-21)

- **What:** `first_last` intent now recognises latest/most recent and the handler answers directly with vessel name, MMSI, timestamp and position from fixes instead of dumping history. Arabic "أحدث" was added to the structured intent.
- **Why:** "When was the latest AIS fix recorded for VIRTUOUS STRIKER?" had no SSB handler, so the document lane answered 2026-12-13 (wrong) from event rows while fixes said 2026-12-08T23:11. Reproduced with eval/phase37/investigate_ind011.py.
- **Evidence:** question-bank smoke 3/3 pass after the fix; unit test in tests/test_ssb_query.py.

## D-091 - A rotated document set can be a no-op; fresh sealed sets use a new seed (2026-12-21)

- **What:** `build_document_sets.py` gained `--seed` for the split shuffle and no longer mutates the shared curated records. The sets generated with `--rotate 1/2` were byte-identical (sealed questions and expected answers), so `document_sealed_*_c1025` is INVALID and must never be run. The genuinely fresh sealed set for the final candidate is `document_sealed_questions_final.jsonl` (sha256 `ed0f2223...`) with expected `D:\backups\sealed_doclane_final\document_sealed_expected.json` (sha256 `e81b3e16...`), generated with seed 20261221.
- **Why:** reusing a consumed sealed set would violate the sealed discipline.
- **Alternatives:** rotation (rejected: not guaranteed to change the set).

## D-092 - Sealed sets for the 1.0.26 candidate (2026-12-21)

- **Structured:** `eval/phase37/sealed_questions_c1025.jsonl` sha256 `0ea297e2...`, expected `D:\backups\sealed_c1025\sealed_expected.json` sha256 `da79f35d...` (rotate 2, never exposed).
- **Document:** `eval/phase37/document_sealed_questions_final.jsonl` sha256 `ed0f2223...`, expected `D:\backups\sealed_doclane_final\document_sealed_expected.json` sha256 `e81b3e16...` (seed 20261221, never exposed).
- **Final candidate:** `rag-backend:1.0.26-candidate`, `sha256:bef4827ed49e1ac91dd67a9e35476b7010f5324751419edfcec664cd008900c8`, source commit `bededeb`.
