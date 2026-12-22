"""Read-only Qdrant inventory: collections, config, points per corpus."""

from __future__ import annotations

import json

from qdrant_client import QdrantClient, models

from app.core.settings import Settings

s = Settings()
q = QdrantClient(url=s.qdrant.url, api_key=s.qdrant.api_key.get_secret_value() or None)
out: dict[str, object] = {"collections": [c.name for c in q.get_collections().collections]}
out["aliases"] = {a.alias_name: a.collection_name for a in q.get_aliases().aliases}
info = q.get_collection(s.qdrant.collection)
vectors = {}
for name, params in (info.config.params.vectors or {}).items():  # type: ignore[union-attr]
    vectors[name] = {"size": params.size, "distance": str(params.distance)}
out["collection"] = {
    "name": s.qdrant.collection,
    "points_count": info.points_count,
    "vectors": vectors,
    "sparse_vectors": list((info.config.params.sparse_vectors or {}).keys()),
    "payload_schema": sorted((info.payload_schema or {}).keys()),
}
counts = {}
for corpus in ("ssb", "main", None):
    flt = None
    if corpus is not None:
        flt = models.Filter(
            must=[models.FieldCondition(key="corpus", match=models.MatchValue(value=corpus))]
        )
    else:
        flt = models.Filter(
            must_not=[models.FieldCondition(key="corpus", match=models.MatchAny(any=["ssb", "main"]))]
        )
    counts[str(corpus)] = q.count(s.qdrant.collection, count_filter=flt, exact=True).count
out["points_by_corpus"] = counts
out["points_needs_review"] = q.count(
    s.qdrant.collection,
    count_filter=models.Filter(
        must=[models.FieldCondition(key="review_ok", match=models.MatchValue(value=False))]
    ),
    exact=True,
).count
out["is_latest_false"] = q.count(
    s.qdrant.collection,
    count_filter=models.Filter(
        must=[models.FieldCondition(key="is_latest", match=models.MatchValue(value=False))]
    ),
    exact=True,
).count
print(json.dumps(out, ensure_ascii=False, indent=1))
