
## D-041 - Repetition-loop answers: normalise-and-detect, cut, never cache (2026-12-12)

Qwen3-8B-AWQ loops on long list answers: the same line again and again with only the
counter changing, until the token budget runs out. Observed live on "ما أساليب الخداع
البحري..." (cache entry bafba693): items 16-74 identical to item 15, a stray "75.",
1800 tokens after the bigger-budget retry, ~72 s end to end; reproduced 10/10 runs at
900 tokens. Fix, in order of preference:

1. **`app/core/textutils.py`** normalises a line (list counter, citation markers and
   punctuation removed; **content digits kept** - stripping them would collapse the UNSC
   list where 2216/2624/2231/2140 differ only in digits) and detects repeats by token-set
   Jaccard > 0.8 **or directional containment** (>= 0.9 of the line's tokens are word
   prefixes of an earlier line), which is what catches a loop line the token budget cut
   mid-word ("...الم"). Bare-number lines ("75.") are always repeats.
2. **`_dedupe_and_cap`** drops repeated and bare-number lines and caps numbered items at
   15 (was 30); `_finish` treats an empty text as not-found. This also cleans the legacy
   looped cache entries on read - cache rows are never deleted.
3. **`enrich.complete`**: on `finish_reason=length` with a repeating tail, cut at the last
   non-repeated line, **skip the 2x retry** (more budget only repeats more) and **never
   cache** the output (stat `llm_loop_detected`).

Rejected for now: raising repetition_penalty 1.08 -> 1.12 / frequency_penalty / max_tokens
- unnecessary: with (1)+(2) the 10-run verification was 0/10 loops, no retry, no cache
writes, 24.6 s average (was 61-72 s). A/B on the full question set against the deployed
1.0.2 was identical everywhere except the methodology question, where the baseline
looped and the fixed build did not.
