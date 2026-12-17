"""Phase 3.1 bilingual calibration preparation (read-only, no threshold change).

For each labelled query it records, for the target evidence and the hard
negatives: dense rank/score, sparse rank/score, fusion rank, reranker score,
whether the current gate accepts the passage, and whether the final hits
contain it. It then compares the current gate with two candidate calibration
rules offline.

Targets are located deterministically: child chunks of the expected document
family whose text contains a required fact string. Nothing is written.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from qdrant_client import models
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.api.services import production_services
from app.core.settings import Settings
from app.db.session import get_engine
from app.retrieval.index import DENSE, SPARSE
from app.retrieval.search import Retriever, permission_filter
from app.retrieval.sparse import query_vector

# id, language, query, target document-key prefix, fact string that must appear in the target
CASES: list[tuple[str, str, str, str, str]] = [
    ("mmsi_en", "en", "What is the MMSI of MSC LEA II?", "ssb:table:tracked-vessels", "636018325"),
    ("mmsi_ar", "ar", "ما هو MMSI الخاص بالسفينة MSC LEA II؟", "ssb:table:tracked-vessels", "636018325"),
    ("arms_en", "en", "Which resolution imposed an arms embargo on the Houthis?", "ssb:obs", "2216"),
    ("arms_ar", "ar", "أي قرار فرض حظر السلاح على الحوثيين؟", "ssb:obs", "2216"),
    ("sanctions_en", "en", "What does the screening guide say about a sanctions match?", "ssb:report:SSB-screening-guide", "sanction"),
    ("sanctions_ar", "ar", "ماذا يقول دليل الفحص عن تطابق العقوبات؟", "ssb:report:SSB-screening-guide", "sanction"),
    ("creole_en", "en", "Which vessel has MMSI 311000246?", "ssb:table:tracked-vessels", "311000246"),
    ("creole_ar", "ar", "أي سفينة تحمل MMSI 311000246؟", "ssb:table:tracked-vessels", "311000246"),
]


def main() -> int:
    s = Settings()
    factory = sessionmaker(bind=get_engine(s))
    pipeline = production_services(s).pipeline()
    base = pipeline.retriever
    # No translator: this preparation must not call the LLM.
    retriever = Retriever(
        s, base.client, base.embedder, base.reranker, base.session_factory, translator=None
    )
    rows: list[dict[str, Any]] = []
    with factory() as session:
        for case_id, lang, query, doc_prefix, fact in CASES:
            target_rows = session.execute(
                text(
                    "SELECT ch.id FROM chunks ch JOIN document_versions dv ON dv.id=ch.version_id "
                    "JOIN documents d ON d.id=dv.document_id WHERE ch.kind='child' "
                    "AND d.document_key LIKE :prefix AND ch.text ILIKE :fact "
                    "AND d.deleted_at IS NULL LIMIT 40"
                ),
                {"prefix": doc_prefix + "%", "fact": f"%{fact}%"},
            ).all()
            targets = {str(r[0]) for r in target_rows}
            if not targets:
                rows.append({"id": case_id, "lang": lang, "query": query, "error": "no target chunk"})
                continue
            dense = base.embedder.embed([query])[0]
            flt = permission_filter([4], corpus=None)
            dres = base.client.query_points(
                s.qdrant.collection_alias,
                query=dense,
                using=DENSE,
                query_filter=flt,
                limit=100,
                with_payload=True,
            ).points
            sp_idx, sp_val = query_vector(query)
            sres = base.client.query_points(
                s.qdrant.collection_alias,
                query=models.SparseVector(indices=sp_idx, values=sp_val),
                using=SPARSE,
                query_filter=flt,
                limit=100,
                with_payload=True,
            ).points
            d_rank = {str(p.payload.get("chunk_id")): i + 1 for i, p in enumerate(dres)}
            d_score = {str(p.payload.get("chunk_id")): p.score for p in dres}
            s_rank = {str(p.payload.get("chunk_id")): i + 1 for i, p in enumerate(sres)}
            s_score = {str(p.payload.get("chunk_id")): p.score for p in sres}
            res = retriever.search(query, [4], corpus=None, top_k=6)
            fusion = {h.chunk_id: (i + 1, h.fusion_score) for i, h in enumerate(res.candidates)}
            rerank = {h.chunk_id: h.rerank_score for h in res.candidates}
            hit_ids = {h.chunk_id for h in res.hits}
            best = max([v for v in rerank.values() if v is not None], default=0.0)
            accepted = best >= s.retrieval.rerank_min_score
            for cid in list(targets)[:5]:
                rows.append(
                    {
                        "id": case_id,
                        "lang": lang,
                        "query": query,
                        "source_lang": next(
                            (p.payload.get("language") for p in dres if str(p.payload.get("chunk_id")) == cid),
                            None,
                        ),
                        "passage_id": cid,
                        "relevance": 1,
                        "dense_rank": d_rank.get(cid),
                        "dense_score": round(d_score.get(cid) or 0.0, 4) if cid in d_score else None,
                        "sparse_rank": s_rank.get(cid),
                        "sparse_score": round(s_score.get(cid) or 0.0, 4) if cid in s_score else None,
                        "fusion_rank": fusion.get(cid, (None, None))[0],
                        "fusion_score": round(fusion.get(cid, (None, 0.0))[1], 4),
                        "rerank_score": None if rerank.get(cid) is None else round(rerank[cid], 4),
                        "gate_accepts": accepted,
                        "in_final_hits": cid in hit_ids,
                    }
                )
            # hard negatives: top-3 reranked non-target candidates
            negs = sorted(
                ((h.chunk_id, h.rerank_score or 0.0) for h in res.candidates if h.chunk_id not in targets),
                key=lambda p: -p[1],
            )[:3]
            for cid, score in negs:
                rows.append(
                    {
                        "id": case_id,
                        "lang": lang,
                        "query": query,
                        "source_lang": next(
                            (p.payload.get("language") for p in dres if str(p.payload.get("chunk_id")) == cid),
                            None,
                        ),
                        "passage_id": cid,
                        "relevance": 0,
                        "dense_rank": d_rank.get(cid),
                        "dense_score": round(d_score.get(cid) or 0.0, 4) if cid in d_score else None,
                        "sparse_rank": s_rank.get(cid),
                        "sparse_score": round(s_score.get(cid) or 0.0, 4) if cid in s_score else None,
                        "fusion_rank": fusion.get(cid, (None, None))[0],
                        "fusion_score": round(fusion.get(cid, (None, 0.0))[1], 4),
                        "rerank_score": None if rerank.get(cid) is None else round(rerank[cid], 4),
                        "gate_accepts": accepted,
                        "in_final_hits": cid in hit_ids,
                    }
                )
    out = Path("eval/phase31/bilingual_labels.json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- offline comparison of gate rules on this small labelled set -------
    def accepted(r: dict[str, Any], rule: str) -> bool:
        score = r.get("rerank_score") or 0.0
        cross = bool(r.get("source_lang")) and r.get("lang") != r.get("source_lang")
        if rule == "current":
            return score >= s.retrieval.rerank_min_score
        if rule == "cross_0.05":
            return score >= (0.05 if cross else s.retrieval.rerank_min_score)
        if rule == "rerank_ranked":
            return (r.get("fusion_rank") or 999) <= 6 and score >= 0.02
        raise ValueError(rule)

    summary = {}
    for rule in ("current", "cross_0.05", "rerank_ranked"):
        rel = [r for r in rows if r.get("relevance") == 1]
        neg = [r for r in rows if r.get("relevance") == 0]
        tp = sum(1 for r in rel if accepted(r, rule))
        fp = sum(1 for r in neg if accepted(r, rule))
        summary[rule] = {
            "relevant": len(rel),
            "negatives": len(neg),
            "recall": round(tp / len(rel), 3) if rel else None,
            "false_accepts": fp,
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        }
    print(json.dumps({"rows": len(rows), "rules": summary}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
