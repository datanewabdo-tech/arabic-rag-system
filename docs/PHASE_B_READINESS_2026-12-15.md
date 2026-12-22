# Readiness report — accuracy hardening (2026-12-15)

Prepared before any 1.0.7 decision. Everything here is **read-only** for the
running system: no image was rebuilt or deployed, no tag was created, no
document was re-ingested, no database row, Qdrant point, upload or volume was
changed, and `eval/phaseb/sealed_v2.jsonl` was not edited.

Builds compared:

| Label | What it is | How it was run |
|---|---|---|
| 1.0.4 | image `rag-backend:1.0.4`, `/app/app` copied to `/tmp/pkg104` (+ `numbermatch.py`) | `PYTHONPATH=/tmp/pkg104:/app` |
| 1.0.6 | image `rag-backend:1.0.6`, `/app/app` copied to `/tmp/basepkg` (+ `numbermatch.py`) | `PYTHONPATH=/tmp/basepkg:/app` |
| 1.0.7 candidate | branch `fix/accuracy-hardening` code in `/tmp/exp`, **not built, no image, no tag** | `PYTHONPATH=/tmp/exp:/app` |

Model, vLLM, BGE-M3, reranker, Qdrant, PostgreSQL and Redis were untouched.
`RETRIEVAL_INCLUDE_NEEDS_REVIEW=false` throughout.

---

## 1. New abstention and completeness sets

Both sets are new files; the sealed set was not touched.

* `eval/phaseb/readiness_abstention.jsonl` — 12 items (A01–A12)
* `eval/phaseb/readiness_completeness.jsonl` — 13 items (C01–C13)
* `eval/phaseb/run_readiness_eval.py` — runner and scorer
* results: `eval/phaseb/results/readiness_*.json`

Items were written from facts checked directly against the stored text
(`units.markdown`) of the Egypt report, the Houthi report, the UDHR PDF, the
CSV and the two workbooks — not from assumptions:

* abstention: 2050 GDP growth, Morocco quota, 2050 population (Arabic), 2010
  missile seizure, Houthi leader name, UDHR marriage age, UDHR death penalty,
  1948 vote count, December 1961 passengers, Wi-Fi 7 band, a department phone
  extension that is not in the corpus, UDHR adoption date. Each was verified to
  be absent from the accessible documents (e.g. `1948`/`death penalty` do not
  occur anywhere in `udhr.pdf`; the CSV stops at 1960; `2050` appears only as a
  climate-scenario horizon).
* completeness: three-year primary-balance targets (EN and AR), FY2023/24
  current-account + FDI, the four RSF challenges, the end-June 2024 ITs, the
  three Yemen resolutions (EN and AR), UDHR Articles 23 and 26, CSV values for
  July and December, n78 uplink/downlink, and the SOE counts.

Two scoring decisions are recorded so the numbers can be audited:

1. **Warnings are not answers.** The pipeline appends machine notes ("Note: some
   numbers in the answer above…", "Note: the source page may be unreliable…",
   "The table on page … could not be read reliably…"). The scorer strips those
   paragraphs before checking, otherwise the boilerplate phrase "were not
   stated" would count as an abstention and inflate the score.
2. **Years in parentheses.** `القرار 2216 (2015)` is a year, but the shared
   matcher reads `(2015)` as −2015 (accounting negative). For four-digit years
   only, the readiness scorer accepts either sign. Without this, C07 failed on a
   correct answer.

### Results

| Set | 1.0.6 | 1.0.7 candidate |
|---|---|---|
| Abstention (12) | **9/12 (75.0 %)** | **7/12 (58.3 %)** |
| Completeness (13) | **10/13 (76.9 %)** | **11/13 (84.6 %)** (10/13 on an earlier run; C13 is unstable) |

Per item (`P` = passed):

| id | 1.0.6 | candidate | id | 1.0.6 | candidate |
|---|---|---|---|---|---|
| A01 gdp growth 2050 | F | F | C01 primary balance EN | P | P |
| A02 Morocco quota | P | P | C02 primary balance AR | P | P |
| A03 population 2050 AR | P | **F** | C03 CA + FDI | P | P |
| A04 2010 missiles | P | **F** | C04 RSF challenges | P | P |
| A05 Houthi leader | P | P | C05 end-June ITs | F | F |
| A06 marriage age | P | P | C06 resolutions EN | P | P |
| A07 death penalty | F | F | C07 resolutions AR | P | P |
| A08 1948 votes | P | P | C08 Article 26 | P | P |
| A09 Dec 1961 | P | P | C09 Article 23 | F | F |
| A10 Wi-Fi 7 band | F | F | C10 July 1959/1960 | P | P |
| A11 phone extension | P | P | C11 Dec 1958/1959 | P | P |
| A12 UDHR adoption date | P | P | C12 n78 MHz | P | P |
| | | | C13 SOE counts | F | P/F |

Latency (no other load): abstention p50 12.4 s (1.0.6) / 12.3 s (candidate),
p95 14.6 s / 12.9 s; completeness p50 11.7 s / 8.8 s, p95 17.6 s / 17.8 s.
All under the 30 s target.

### What the failures are

**R1 — a warning can turn a refusal into an "answer" (both builds, wider in the
candidate).** `NOT_FOUND_MIN_CONTENT = 40`. `_number_check` appends the coverage
warning, then `_finish` sees the refusal sentence, strips it, finds ≥ 40
characters of "content" (the warning), and returns `not_found=False` with a text
that contains **only the warning**. The user gets no answer at all and the flag
says an answer was given.

The candidate triggers this more often because its coverage check runs on
`question + translation`: an English question about the Houthi report gains the
Arabic term `الصواريخ` and is scored against Arabic table rows, producing a
phantom gap. A03/A04 were clean refusals on 1.0.6 and became warning-only
responses on the candidate. This is a **measured regression** (9/12 → 7/12) and
it is the reason the abstention column cannot be called an improvement.

**R2 — empty completions end up as note-only answers (both builds).** A01 and
A10 return only the two warnings. In the A01 case a trace showed the coverage
retry hitting `HTTP 400 … maximum context length is 8192 tokens` after the hint
was appended, so the last text was empty and only warnings remained. Regardless
of the exact trigger, a response with no answer body and `not_found=False` is a
user-visible failure.

**R3 — narrative question routed to `table_calc` (C05, both builds).** "Which
end-June 2024 indicative targets were met…" is answered from an unrelated table
row on page 64 (`"September 15, 2024"`, `922.87`, `Missed`) instead of the
narrative on page 29 that lists the six targets. The table route picked a table
from the right document but the wrong table.

**R4 — wrong article selected (C09, both builds).** The answer summarises
Article 22 (social security) and attributes it to Article 23. Page 6, which
contains both, was retrieved; this is a generation/selection error, not a
retrieval gap.

**R5 — unsupported claim (A07, both builds).** Asked what the UDHR says about
the death penalty, the answer claims it is "mentioned in Article 12" and could
be applied. The UDHR never mentions the death penalty; Article 11(2) is about
retroactive penalties. Neither build refuses.

**R6 — completeness variance.** C13 passed on the candidate's second run and
failed on the first; 1.0.6 failed it twice. The failing answers give the 74 %
public-investment share but omit the entity counts (207 and/or 59) even though
page 98 was retrieved.

---

## 2. Sealed set: 1.0.4 vs 1.0.6 vs the candidate

Same six questions, same role set, same scorer, one session per build
(`eval/phaseb/run_sealed_compare.py`; results in
`eval/phaseb/results/sealed_compare_*.json`). The sealed file is unchanged.

| id | 1.0.4 | 1.0.6 | candidate |
|---|---|---|---|
| S1 Egypt IMF quota (EN) | F — empty answer | P | P |
| S2 Egypt IMF quota (AR) | F — page | F — page | F — page |
| S3 current account (EN) | P | P | P |
| S4 current account (AR) | P | P | P |
| S5 SOE counts (EN) | F — answered "0 and 0" | P | P |
| S6 Houthi listing | P — mentions 2624/2022 | F — 2216/2015 | F — 2216/2015 |
| **Total** | **3/6** | **4/6** | **4/6** |

* **S2 is a page-expectation artefact, not a retrieval failure.** All three
  builds answer `2,037.10` million SDR. On the candidate the citation `[3]` is
  page 64, whose stored text contains `2,037.10`; the item demands page 7. The
  substantive answer is correct and correctly cited. If the check were "the
  cited source contains the value", 1.0.6 and the candidate would be 5/6 and
  1.0.4 4/6. I did not change the item.
* **S6 remains the real sealed failure** in both 1.0.6 and the candidate: the
  answer uses Resolution 2216 (2015, arms embargo) instead of 2624 (2022). Page
  6 was retrieved and its clean unit contains all three resolutions, so this is
  a generation/selection error, not a retrieval gap. 1.0.4 "passed" only because
  it mentioned 2624 in a caveat and then said the question could not be
  determined.
* **S1/S5 show the 1.0.4 baseline is genuinely worse:** an empty answer, and a
  confident "0 companies, 0 Economic Authorities".
* Latencies for this comparison were measured while a CPU-only Docling job was
  running, so only the relative ordering (candidate ≈ 1.0.6 < 1.0.4 on p50) is
  meaningful.

The candidate does **not** improve on 1.0.6 on the sealed set in this run; the
held-out result (18/18 vs 15/18) stands on its own set and is not contradicted,
but it is not evidence for the sealed set.

---

## 3. TableFormer accurate mode on a copy of the Egypt PDF

Throwaway container from `rag-backend:1.0.6`, `--network none`, CPU only, the
PDF **copy** at `/work/egyea-copy.pdf`, OCR disabled, Docling 2.154.0, same
artifacts path. Pages 34, 50–61 and 65 (printed 27, 43–54, 58) were converted
twice: `FAST` and `ACCURATE`, one page per conversion.

**Offline weights: available.** Both are already in the offline model store:
`/models/docling/docling-project--docling-models/model_artifacts/tableformer/accurate/tableformer_accurate.safetensors`
(203 MB) and `…/fast/tableformer_fast.safetensors` (139 MB). The experiment ran
with networking disabled, so no download is needed to switch modes.

**Numeric recall is not the problem.** Compared with the PDF text layer
(pypdfium2), every mode keeps 95–100 % of the page's numeric tokens. The damage
in the stored extraction is **column/row assignment**, not missing values.

What accurate mode actually changes (header/year structure of the first table on
the page):

| page (printed) | stored | fast | accurate | verdict |
|---|---|---|---|---|
| 34 (27) text table | 2 cols | 3 cols | 2 cols | no change |
| 50 (43) Table 1 | 6 cols, years scrambled | 3 cols, header duplicated | **13 cols, correct year headers; `Real GDP 3.3 6.7 3.8 2.7 2.4 4.1 3.6 4.1 4.6 5.0 5.2 5.4` matches the image** | **fixes the page** |
| 51 (44) Table 2a | 4 cols | 2 cols | 2 cols | no improvement |
| 52 (45) Table 2b | 7 cols | 7 cols, garbled | 2 cols | no improvement |
| 53 (46) Table 3a | 1 col | 1 col | 1 col | no improvement |
| 54 (47) Table 3b | 5 cols | 4 cols | **9 cols, years separated** | **fixes the page** |
| 55 (48) Table 4 | 6 cols | 0 cols | 3 cols | worse than stored |
| 56 (49) Table 5 | 8 cols | 3 cols | 3 cols, header duplicated | worse than stored |
| 57 (50) Table 6 | 6 cols | 4 cols | 3 cols | worse than stored |
| 58 (51) Table 7a | 2 cols | 4 cols | 1 col | no improvement |
| 59 (52) Table 7b | 5 cols | 4 cols | 1 col | no improvement |
| 60 (53) Table 8 | 6 cols | 7 cols | **10 cols, years separated** | **fixes the page** |
| 61 (54) Table 9 | 3 cols | 13 cols | **13 cols** | **fixes the page** |
| 65 (58) Table 12b | 2 cols | 4 cols | **4 cols, condition text kept** | **fixes the page** |

Cost (CPU, 8 threads): fast 1.1–8.0 s per page, accurate 1.3–22.3 s per page
(median ≈ 4.4 s vs ≈ 11.9 s, about 2.7×). On the pages accurate still breaks, the
markdown inflates badly — page 53 is 98,325 characters against 6,944 stored
(14×), because merged-cell text is repeated in every cell; that would blow up
chunk sizes and embedding cost.

**Verdict:** accurate mode is a genuine fix for the single-header-band tables
(pages 50, 54, 60, 61, 65) and no fix at all for the multi-band/merged-header
tables (51, 52, 53, 55–59). Switching it on globally would triple table time and
inflate 9 of 14 pages with no accuracy gain. It is worth using as a **per-page
retry when a table fails the structural check**, together with a re-ingestion of
the Egypt report — which is a data operation and was not done here. It is not a
1.0.7 hotfix by itself.

Note the interaction: pages 50/54/60/65 are exactly the pages whose stored
extraction carries the "unreliable" warning. Re-extracting them with accurate
mode would remove a warning that currently pushes correct answers into the
note-only failure described in R1/R2.

---

## 4. "Hacker News" and structured JSON: real cases, wrong diagnosis

The plan item stays, but it must be reworded. There is no "structured JSON
retrieval" failure: the file is parsed into 51 chunks and the text is present.
The failure is that **every one of its Qdrant points is filtered out**.

Failing messages (conversation `3e7c0c93-4f6d-489e-ad80-a40ef34f12d7`):

| message id | question | answer |
|---|---|---|
| `71618a2e-f638-47d2-877d-21eafe297e77` | Which story mentions sharing LLM compute across a private network, who posted it, and what is its URL? | not found |
| `ba84d2cf-ba0a-463f-a68d-d5deeeaef613` | When is Cisco scheduled to pull OpenDNS from Belgium…? | not found |
| `7029985a-fa10-4ee6-b18b-2b6b68023863` | Which posts deal with security incidents, vulnerabilities, or cyberattacks? | not found |
| `a8dc033d-7548-4878-b916-be334d9b97d9` | repeat of the LLM-compute question | not found |

Re-run today: all three return `not_found=True`, with 0–20 candidates and no
sources.

The file does contain the answers: "Napster vibe: Share LLM compute across your
private network" (author `Gramscii`, URL `github.com/Gramscii-Git/gramscii-network`),
"Cisco will pull OpenDNS from Belgium 17th Dec" (author `rustyhancock`,
theregister.com), and stories such as "RCE Vulnerability Found in MasonRat".

Cause: `backend/app/ingestion/stages/indexing.py` stamps
`"review_ok": str(v.status) == "ready"` **when the points are built**. For
`news.txt.txt` (version `a4cb0666…`, status `ready`, `needs_review=false`,
quality 1.0) all 51 points carry `review_ok=False`, while every other PDF/DOCX/
XLSX document carries `True`. `permission_filter()` (correctly) requires
`review_ok=true`, so the whole document is invisible. The two TARANIS documents
carry the same flag and are excluded on purpose; `news.txt.txt` is not a
`needs_review` document and should not be excluded.

So the plan item should read: *"documents indexed while their version was not
yet `ready` are permanently invisible (`review_ok` is stamped at embed time and
never refreshed); reproduce with `news.txt.txt` and messages 71618a2e / ba84d2cf
/ 7029985a"*. The "structured JSON" framing should be dropped.

---

## 5. Decision

**The candidate cannot be called 1.0.7 yet.** Against the new abstention set it
regresses 9/12 → 7/12; the sealed set is unchanged at 4/6 (5/6 if the S2 page
expectation is read as a dataset artefact); the Houthi listing answer is wrong in
both 1.0.6 and the candidate; and four abstention responses on the candidate
(two on 1.0.6) contain only warnings.

Before a 1.0.7 candidate can be judged, four things need a fix and a re-run of
these exact files:

1. **R1/R2 (blocking):** the caution must not be appended to a refusal, and an
   empty body must end as `not_found`, never as a warning-only answer.
   Concretely: decide `not_found` before adding notes, and do not count note text
   toward `NOT_FOUND_MIN_CONTENT`. Also stop using the translation in
   `table_coverage_gaps`, or restrict it to questions that actually name a table
   row.
2. **S6:** resolution selection must prefer the resolution that matches the
   question's subject (terrorist listing → 2624/2022), or the route must refuse
   rather than substitute 2216.
3. **C05:** `table_calc` must not answer a narrative "which targets were met"
   question from an arbitrary table row; fall back to `fact` when no table
   header matches the question's entities.
4. **Hacker News visibility:** stamp `review_ok` from `needs_review` (or refresh
   the payload when the version reaches `ready`) and re-check that the 51 points
   become retrievable.

Accurate-mode TableFormer is a separate, larger change (per-page retry +
re-ingestion) and is not required for 1.0.7.

No deploy, no tag, no re-ingestion was performed. The new evaluation files and
results are in the working tree and are **not committed**; waiting for your
decision.
