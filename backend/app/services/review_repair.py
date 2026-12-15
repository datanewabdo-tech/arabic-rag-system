"""Repair ``review_ok`` payloads from the units' authoritative review state.

The retrieval filter (``permission_filter``) excludes points whose
``review_ok`` is false, and the value is a snapshot taken when the points were
built. A version indexed while it was still ``EMBEDDING`` can therefore carry a
stale false forever, even though nothing in its extraction needed review.

This module compares the stored payload with the authoritative state
(``Unit.needs_review``, the same flags ``FinalizeStage`` uses) and can rewrite
only the stale ``review_ok`` values. It never touches text, vectors, ids, source
metadata or any other payload field, and it is idempotent: after a repair a new
scan finds nothing to do.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import DocumentVersion, Unit

REVIEW_OK = "review_ok"


@dataclass
class VersionReview:
    """One document version: authoritative review state vs. what the index says."""

    version_id: str
    file_name: str
    status: str
    flagged_units: int = 0
    total_units: int = 0
    points: int = 0
    review_ok_points: int = 0
    not_review_ok_points: int = 0
    point_ids_to_repair: list[str] = field(default_factory=list)

    @property
    def expected_review_ok(self) -> bool:
        """True when no unit of the version is flagged for review."""
        return self.flagged_units == 0

    @property
    def wrong_points(self) -> int:
        """Points whose stored value differs from the authoritative one."""
        return self.not_review_ok_points if self.expected_review_ok else self.review_ok_points

    @property
    def needs_repair(self) -> bool:
        return self.wrong_points > 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "version_id": self.version_id,
            "file_name": self.file_name,
            "status": self.status,
            "flagged_units": self.flagged_units,
            "total_units": self.total_units,
            "expected_review_ok": self.expected_review_ok,
            "points": self.points,
            "review_ok_points": self.review_ok_points,
            "not_review_ok_points": self.not_review_ok_points,
            "wrong_points": self.wrong_points,
            "needs_repair": self.needs_repair,
            "point_ids_to_repair": self.point_ids_to_repair,
        }


def version_review_states(session: Session) -> list[VersionReview]:
    """Authoritative review state for every version (read-only)."""
    versions = session.execute(
        select(DocumentVersion.id, DocumentVersion.file_name, DocumentVersion.status)
    ).all()
    flagged = dict(
        session.execute(
            select(Unit.version_id, func.count())
            .where(Unit.needs_review.is_(True))
            .group_by(Unit.version_id)
        ).all()
    )
    total = dict(
        session.execute(select(Unit.version_id, func.count()).group_by(Unit.version_id)).all()
    )
    return [
        VersionReview(
            version_id=str(vid),
            file_name=str(name),
            status=str(getattr(status, "value", status)),
            flagged_units=int(flagged.get(vid, 0)),
            total_units=int(total.get(vid, 0)),
        )
        for vid, name, status in versions
    ]


def _version_filter(version_id: str) -> models.Filter:
    return models.Filter(
        must=[models.FieldCondition(key="version_id", match=models.MatchValue(value=version_id))]
    )


def _review_filter(version_id: str, ok: bool) -> models.Filter:
    return models.Filter(
        must=[
            models.FieldCondition(key="version_id", match=models.MatchValue(value=version_id)),
            models.FieldCondition(key=REVIEW_OK, match=models.MatchValue(value=ok)),
        ]
    )


def index_review_state(
    client: QdrantClient,
    collection: str,
    states: list[VersionReview],
    *,
    scroll_limit: int = 256,
) -> list[VersionReview]:
    """Fill point counts and the exact point ids that carry the wrong value."""
    for row in states:
        vid = row.version_id
        row.points = client.count(collection, count_filter=_version_filter(vid), exact=True).count
        row.review_ok_points = client.count(
            collection, count_filter=_review_filter(vid, True), exact=True
        ).count
        row.not_review_ok_points = row.points - row.review_ok_points
        row.point_ids_to_repair = []
        if not row.needs_repair or row.points == 0:
            continue
        wanted = not row.expected_review_ok  # points with the opposite value
        flt = _review_filter(vid, wanted)
        offset: Any = None
        while True:
            points, offset = client.scroll(
                collection,
                scroll_filter=flt,
                limit=scroll_limit,
                offset=offset,
                with_payload=False,
                with_vectors=False,
            )
            row.point_ids_to_repair.extend(str(p.id) for p in points)
            if offset is None:
                break
    return states


def build_manifest(
    client: QdrantClient, collection: str, states: list[VersionReview]
) -> dict[str, Any]:
    """Dry-run document: what is wrong, where, and what it should be."""
    rows = index_review_state(client, collection, states)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "collection": collection,
        "mode": "dry-run",
        "summary": {
            "versions": len(rows),
            "versions_needing_repair": sum(1 for r in rows if r.needs_repair),
            "points_needing_repair": sum(r.wrong_points for r in rows),
            "points_total": sum(r.points for r in rows),
        },
        "versions": [r.as_dict() for r in rows],
    }


def _group_by_value(entries: dict[str, Any]) -> dict[bool, list[str]]:
    groups: dict[bool, list[str]] = {}
    for pid, value in entries.items():
        groups.setdefault(bool(value), []).append(pid)
    return groups


def apply_repair(
    client: QdrantClient,
    collection: str,
    states: list[VersionReview],
    backup_path: Path,
) -> dict[str, Any]:
    """Write the authoritative value on exactly the stale points, after a backup.

    The backup stores, per version, the previous value of every point that will
    be touched, so :func:`restore_repair` can put the index back exactly.
    """
    rows = index_review_state(client, collection, states)
    plan = [r for r in rows if r.needs_repair]
    backup: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(),
        "collection": collection,
        "versions": {},
    }
    for row in plan:
        groups = _group_by_value(
            {pid: not row.expected_review_ok for pid in row.point_ids_to_repair}
        )
        backup["versions"][row.version_id] = {
            "file_name": row.file_name,
            "expected_review_ok": row.expected_review_ok,
            "previous_values": {str(v): ids for v, ids in groups.items()},
        }
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path.write_text(json.dumps(backup, ensure_ascii=False, indent=1), "utf-8")
    updated = 0
    for row in plan:
        client.set_payload(
            collection,
            payload={REVIEW_OK: row.expected_review_ok},
            points=row.point_ids_to_repair,
            wait=True,
        )
        updated += len(row.point_ids_to_repair)
    after = index_review_state(client, collection, states)
    return {
        "mode": "apply",
        "backup_path": str(backup_path),
        "versions_repaired": len(plan),
        "points_updated": updated,
        "remaining_wrong_points": sum(r.wrong_points for r in after),
    }


def restore_repair(client: QdrantClient, collection: str, backup_path: Path) -> dict[str, Any]:
    """Put every backed-up point back to the value it had before the repair."""
    backup = json.loads(backup_path.read_text("utf-8"))
    restored = 0
    for version in (backup.get("versions") or {}).values():
        for value, ids in (version.get("previous_values") or {}).items():
            if not ids:
                continue
            client.set_payload(
                collection,
                payload={REVIEW_OK: value == "True"},
                points=list(ids),
                wait=True,
            )
            restored += len(ids)
    return {"mode": "restore", "backup_path": str(backup_path), "points_restored": restored}
