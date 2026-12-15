"""Qdrant index: one collection per embedding model, reached through an alias.

* Named vectors: ``dense`` (cosine, bge-m3) and sparse ``bm25`` (IDF modifier).
* Payload (CLAUDE.md §5.2): chunk_id, document_id, version_id, is_latest, file_name,
  file_type, page, slide, sheet, heading_path, language, allowed_role_ids, parent_id,
  created_at, quality_score (+ text, kind, line range for display).
* Payload indexes on the filter fields so permission (allowed_role_ids) and is_latest
  filters run inside the query (non-negotiable #1).
* New versions are indexed with is_latest=false and flipped on promotion; superseded
  versions' points are deleted (files stay in storage for audit).
"""

from __future__ import annotations

import uuid
import warnings
from collections.abc import Sequence
from typing import Any

from qdrant_client import QdrantClient, models

from app.core.settings import Settings

DENSE = "dense"
SPARSE = "bm25"
KEYWORD_FIELDS = ("document_id", "version_id", "file_type", "language", "chunk_id")
INTEGER_FIELDS = ("allowed_role_ids", "page", "slide")
BOOL_FIELDS = ("is_latest",)


def make_client(settings: Settings) -> QdrantClient:
    """Qdrant client from settings."""
    key = settings.qdrant.api_key.get_secret_value() or None
    with warnings.catch_warnings():
        # Qdrant is reached over the internal Docker network (no TLS inside the host);
        # the key still keeps other containers / processes out.
        warnings.filterwarnings("ignore", message="Api key is used with an insecure connection")
        return QdrantClient(url=settings.qdrant.url, api_key=key, timeout=60)


class QdrantIndex:
    """Thin wrapper with the operations ingestion needs."""

    def __init__(self, client: QdrantClient, alias: str, collection: str, dim: int) -> None:
        """``collection`` is the physical name; ``alias`` is what queries use."""
        self.client, self.alias, self.collection, self.dim = client, alias, collection, dim

    def ensure(self) -> None:
        """Create the collection, payload indexes and alias if missing (idempotent)."""
        existing = {c.name for c in self.client.get_collections().collections}
        if self.collection not in existing:
            self.client.create_collection(
                self.collection,
                vectors_config={
                    DENSE: models.VectorParams(size=self.dim, distance=models.Distance.COSINE)
                },
                sparse_vectors_config={
                    SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)
                },
            )
            for f in KEYWORD_FIELDS:
                self.client.create_payload_index(
                    self.collection, f, models.PayloadSchemaType.KEYWORD
                )
            for f in INTEGER_FIELDS:
                self.client.create_payload_index(
                    self.collection, f, models.PayloadSchemaType.INTEGER
                )
            for f in BOOL_FIELDS:
                self.client.create_payload_index(self.collection, f, models.PayloadSchemaType.BOOL)
        aliases = {a.alias_name: a.collection_name for a in self.client.get_aliases().aliases}
        if self.alias not in aliases:
            self.client.update_collection_aliases(
                change_aliases_operations=[
                    models.CreateAliasOperation(
                        create_alias=models.CreateAlias(
                            collection_name=self.collection, alias_name=self.alias
                        )
                    )
                ]
            )

    def upsert(self, points: Sequence[dict[str, Any]], batch: int = 64) -> None:
        """Upsert points: dicts with id, dense, sparse_indices, sparse_values, payload."""
        for i in range(0, len(points), batch):
            self.client.upsert(
                self.collection,
                wait=True,
                points=[
                    models.PointStruct(
                        id=str(p["id"]),
                        vector={
                            DENSE: p["dense"],
                            SPARSE: models.SparseVector(
                                indices=p["sparse_indices"], values=p["sparse_values"]
                            ),
                        },
                        payload=p["payload"],
                    )
                    for p in points[i : i + batch]
                ],
            )

    def _version_filter(self, version_id: uuid.UUID) -> models.Filter:
        return models.Filter(
            must=[
                models.FieldCondition(
                    key="version_id", match=models.MatchValue(value=str(version_id))
                )
            ]
        )

    def delete_version(self, version_id: uuid.UUID) -> None:
        """Remove every point of a version."""
        self.client.delete(
            self.collection,
            points_selector=models.FilterSelector(filter=self._version_filter(version_id)),
            wait=True,
        )

    def set_latest(self, version_id: uuid.UUID, latest: bool) -> None:
        """Flip is_latest on every point of a version."""
        self.client.set_payload(
            self.collection,
            payload={"is_latest": latest},
            points=models.FilterSelector(filter=self._version_filter(version_id)),
            wait=True,
        )

    def set_review_ok(self, version_id: uuid.UUID, ok: bool) -> None:
        """Rewrite review_ok on every point of a version (repair after a status change)."""
        self.client.set_payload(
            self.collection,
            payload={"review_ok": ok},
            points=models.FilterSelector(filter=self._version_filter(version_id)),
            wait=True,
        )

    def set_roles(self, document_id: uuid.UUID, role_ids: list[int]) -> None:
        """Visibility change: rewrite allowed_role_ids on all of a document's points."""
        self.client.set_payload(
            self.collection,
            payload={"allowed_role_ids": role_ids},
            points=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id", match=models.MatchValue(value=str(document_id))
                        )
                    ]
                )
            ),
            wait=True,
        )

    def switch_alias(self) -> str | None:
        """Point the alias at this collection in one atomic operation; return the old one."""
        aliases = {a.alias_name: a.collection_name for a in self.client.get_aliases().aliases}
        old = aliases.get(self.alias)
        ops: list[Any] = []
        if old is not None:
            ops.append(
                models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=self.alias))
            )
        ops.append(
            models.CreateAliasOperation(
                create_alias=models.CreateAlias(
                    collection_name=self.collection, alias_name=self.alias
                )
            )
        )
        self.client.update_collection_aliases(change_aliases_operations=ops)
        return old

    def count(self) -> int:
        """Points in this collection."""
        return self.client.count(self.collection, exact=True).count

    def count_version(self, version_id: uuid.UUID) -> int:
        """Number of points of a version."""
        return self.client.count(
            self.collection, count_filter=self._version_filter(version_id), exact=True
        ).count
