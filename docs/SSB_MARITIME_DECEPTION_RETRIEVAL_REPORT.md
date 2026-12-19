# Maritime deception question - retrieval report

Question: `ما أساليب الخداع البحري التي يعرضها التقرير؟`
("What maritime deception methods does the report show?")

## 1. Which report is relevant

`houthi.ocr.areng.300dpi.pdf` - the Houthi intelligence report in the SSB
corpus (OCR of an Arabic/English document). It is the only ingested report that
describes maritime deception methods in this form (dark activity, AIS/GNSS
manipulation, identity laundering, flag hopping, ship-to-ship transfers,
forged documents).

## 2. Is it available and searchable

| Check | Result |
|---|---|
| Exists in PostgreSQL | yes (`ssb:doc`/observation document with chunks) |
| Indexed in Qdrant | yes (points are returned for this query) |
| Searchable by `chat_user` | yes - the answer cites pages 14, 15, 3, 22, 20 |
| Permissions | no restriction for `chat_user` |
| Reranker | the relevant passages rank well for the Arabic query |

## 3. Retrieval path

Arabic question -> Arabic source (the OCR text is mostly Arabic). Dense and
sparse both contribute; the reranker kept the report passages. Generation
produced a 9-item answer in Arabic, each item citing the source; the answer
also carries the standard "numbers could not be tied precisely" warning where
applicable. Wall time about 13-29 s.

The answer is source-grounded: it names the actual file and pages rather than
inventing a report. If several reports had matched, the passages would have been
cited with their distinct sources.

## 4. English variant

`What maritime deception methods does the report describe?` was added as a
regression test (English question -> Arabic source). It returns `not found`:
the cross-lingual reranker scores (0.03-0.09) stay below the 0.22 gate and the
cross-lingual rescue accepted nothing for this query. This is the known
Arabic-English calibration limitation recorded in Phase 3.0; no threshold was
changed (that requires a separately approved calibration experiment).

## 5. Conclusions

* The Arabic question is supported by the existing architecture and is
  source-grounded.
* The English variant is a retrieval limitation, not a generation failure: no
  evidence reached the context.
* The frontend error reported at the time came from an LLM connection failure,
  not from this retrieval path.
