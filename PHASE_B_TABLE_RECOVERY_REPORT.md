# Phase B — Table recovery experiment (IMF Egypt report)

Date: 2026-12-14. Target pages (stored PDF numbering): **34, 50–61, 65**.
Input: a **copy** of the original PDF (`/tmp/egyea-copy.pdf`, from
`originals/c0/c04f584b…pdf`, version `cea849b0-629a-49d9-b19a-da76f490e8e7`).
Nothing was re-ingested, reprocessed, overwritten or written to Qdrant or the database.

Tooling: `eval/table_recovery.py`, run inside the backend container with
**pypdfium2 5.15.2** (already in the image) for word rectangles, plus the stored
Docling markdown for comparison. Page images rendered at 2× and saved under
`eval/diagnostics/recovery_images/`.

## What was tried

1. **Character-box reconstruction** (chars → lines → words → column clusters).
   Result: unusable. The text layer emits characters interleaved across columns
   (`"1 3 8 0 0 %7 4 7fh h l d…"`), because cells are drawn in a non-left-to-right order.
2. **Word-rectangle reconstruction with left-edge clustering.**
   Result: wrong column count (e.g. 2 columns for the 10-column RSF table), because
   numeric columns are right-aligned: their left edges vary with the number width.
3. **Projection-profile columns** (x-ranges covered by most rows) with word-to-band
   assignment. Result: better for label columns, still merged many numeric columns
   (e.g. 5 bands for the Balance of Payments table) and recovered no block on pages
   where every header line is years only (34, 65).

The stored extraction was better than all three experimental reconstructions, which
is the honest headline: text-position heuristics do not recover these tables.

## Original vs experimental extraction (representative pages)

| Page | Stored (Docling) | Experimental (pdfium positions) |
|---|---|---|
| 34 (VAT table) | 2 columns: `"4% withholding tax on freezone companies' exports to the local market"`, `"13,784 0.07%"` | no table block (header line has no numeric cell) |
| 50 (macro table) | header `2021/22 2022/23 2020/21`, `2023/24 2024/25`, … (years merged and reordered) | no table block |
| 51 (balance of payments) | 7 header cells, years merged across columns | 6 bands for ~12 real columns, rows misaligned |
| 60 (Table 8) | header `2020/21 2021/22 2022/23`, `2023/24 2024/25 2025/26 2026/27`, `2027/28 2028/29 2029/30` | 5 bands; rows keep several values in one cell |
| 65 (RSF phasing) | 2 columns (`Amount / Availability Date`, `Quota Condition`), rows collapsed | no table block |

The rendered page image (inspected, kept in `eval/diagnostics/recovery_images/`)
shows a normally laid-out text table; the information is visually present. The limit
is the PDF's text layer and its cell geometry, not the page.

## Verified values (from the stored text, cross-checked against the page)

- Page 34: `Remove exemption on crude oil, with VAT rate at 10% 42,418 0.21%`;
  `Remove exemptions on construction 54,783 0.27%`. These are correct in the stored
  text but are not separated into columns.
- Page 65: `Total 1,000.00 49.00` (SDR million / percent of quota); each reform phase
  is 100.00 SDR million (4.9 percent of quota).
- Page 60 (Table 8): the 2029/30 values are the last entries of each row
  (real GDP 5.4, end-of-period CPI 5.3); the middle years cannot be assigned
  unambiguously because the row has 13 values for 10 year columns.

## Corrected table structure (what the evidence supports)

- The stored header is **multi-row with merged year cells**; a correct structure
  needs the year row expanded to one column per year, with the "3rd review",
  "Actual" and "Proj." sub-header rows attached to the right years.
- Row values are emitted in reading order, so the *k*-th value belongs to the *k*-th
  year column **only if** the extra review/actual columns are accounted for. The
  counts do not always reconcile (13 values vs 10 columns), so this cannot be done
  without knowing the exact column set.

## Unresolved ambiguities

- Whether a merged year cell covers 1, 2 or 3 columns on each page.
- Which values belong to "3rd review" / "Actual" columns versus the year columns.
- Page 65's four logical fields (date, amount, quota %, condition) merged into two cells.

## Accuracy limitations

Position-aware text extraction cannot recover these tables; a **table-structure
model** is required. Practical options in the current stack: Docling TableFormer in
accurate mode (a configuration change, to be measured), or a vision model on the
rendered page (Qwen3-VL is already used for charts; it would need a measurement of
table accuracy and time on this GPU). The experiment therefore recommends no
automatic replacement of the stored content; the system instead marks these tables
`structure_unreliable`, excludes them from SQL, and warns on answers that cite them.

## Reproduce

```bash
docker exec rag-prod-api-1 sh -c "cp /data/storage/originals/c0/c04f584b…pdf /tmp/egyea-copy.pdf"
docker cp eval/table_recovery.py rag-prod-api-1:/tmp/
docker exec -w /app -e PYTHONPATH=/app rag-prod-api-1 \
  /app/.venv/bin/python /tmp/table_recovery.py --pdf /tmp/egyea-copy.pdf \
  --version cea849b0-629a-49d9-b19a-da76f490e8e7 --out /tmp/recovery
```
