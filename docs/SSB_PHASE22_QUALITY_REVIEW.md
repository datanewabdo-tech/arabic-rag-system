# SSB Phase 2.2 - quality review (`needs_review` records)

Read-only review of the 51 flagged SSB versions (55 units). Nothing was
re-processed or modified. Classifications were re-verified with the current
quality logic (`app.ingestion.quality.assess`) against the stored unit text.

## 1. Categories

| Category | Units | Versions | Verified classification | Proposed treatment | Human approval |
|---|---:|---:|---|---|---|
| Cyrillic text (Russian/Ukrainian) | 41 | 41 | **false positive** of the old Arabic/English-only plausibility check; the current logic accepts them | re-process after authorization so they are indexed | yes for the re-process (no code change needed) |
| Markdown code spans (`gps-event`, `documents.jsonl`) | 6 | 2 documentation files | **false positive** of the noisy-token heuristic; code spans are now ignored | re-process after authorization | yes |
| Short Arabic headlines with no "ال" | 4 | 4 | **uncertain** - plausibly valid headlines, but the article calibration was built on prose | headline-aware rule (§2) + human review | **yes** |
| Hebrew Telegram posts | 3 | 3 | **correct rejection** - Hebrew is outside the supported scripts (Latin, Cyrillic, Arabic) | keep excluded; document the limitation | yes (only if Hebrew support is wanted) |
| Reversed Arabic words | 1 | 1 | **genuine corruption signal** - the text layer is reversed | re-extract the page / OCR fallback on re-process, or manual review | yes |

Re-assessment with the current logic: **51 of 55 units would now be accepted,
4 remain rejected** (3 Hebrew, 1 reversed Arabic). The 51 versions keep their
stored `needs_review` status until an authorised re-process.

## 2. Proposed Arabic headline-aware rule

Current rule: the definite-article heuristic applies when the text is
predominantly Arabic script (non-Persian) with >= 15 Arabic words and < 3 % of
words starting with "ال" (calibrated on prose).

Proposal: apply it only to **prose-like** Arabic:

* at least 30 Arabic-script words (instead of 15), **and**
* at least one of: two sentence terminators (`.` `؟` `!` `؛`) or two
  paragraph breaks, **and**
* the existing script-dominance and Persian/Urdu exemptions.

Rationale: a headline is a short single line and frequently has no "ال"; the
heuristic was never meant for it. Keeping the other quality signals
(plausibility, valid words, reversal, noise) means a long gibberish text is
still rejected by them.

Risk: a long headline-like gibberish could evade this one reason; it would
still have to pass the plausibility and valid-word signals. The rule is
**proposed, not implemented** - it changes an existing safeguard and needs
evidence from a human-labelled sample first.

## 3. Hebrew limitation

Hebrew is not one of the supported writing systems (Latin, Cyrillic, Arabic -
the languages in scope are English, Arabic, Russian, Ukrainian, Persian). The
3 Hebrew posts are stored with their original text and metadata but not
indexed. Supporting Hebrew would mean extending `text_plausibility`,
`letter_share` and the single-script word rule, and is out of scope for this
phase.

## 4. Reversed Arabic remediation

The single reversed unit is real corruption of the extracted text layer, not a
false positive. Options, in order:

1. Re-process with the existing fallback chain (quality detects the reversal,
   renders the page and retries with OCR). Requires authorization.
2. Use the existing `repair_payload` only when `repair_trustworthy` says the
   reversal is sporadic.
3. Manual review of the page.

No action was taken in this phase.

## 5. Regression tests

`backend/tests/test_quality_scripts.py` covers the corrected logic and the
unchanged rejections: reversed-Arabic flagged, Hebrew rejected as unsupported,
Arabic gibberish without "ال" still flagged, mojibake still rejected, and
Russian/Ukrainian/Persian/Markdown accepted.
