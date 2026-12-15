"""review_ok repair: dry-run, apply, idempotency, backup/restore on a throwaway store."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from app.services.review_repair import (
    VersionReview,
    apply_repair,
    build_manifest,
    index_review_state,
    restore_repair,
)

READY_VID = str(uuid.uuid4())
REVIEW_VID = str(uuid.uuid4())
P1, P2, P3, P4, P5 = (str(uuid.uuid4()) for _ in range(5))


def _client() -> object:
    from qdrant_client import QdrantClient

    try:
        return QdrantClient(":memory:")
    except Exception:  # pragma: no cover - local mode unavailable
        pytest.skip("qdrant local mode not available")


def _seed(client: object, collection: str, points: list[tuple[str, str, bool]]) -> None:
    from qdrant_client import models

    client.create_collection(  # type: ignore[attr-defined]
        collection, vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE)
    )
    client.upsert(  # type: ignore[attr-defined]
        collection,
        points=[
            models.PointStruct(
                id=pid,
                vector=[0.1, 0.2],
                payload={
                    "version_id": vid,
                    "review_ok": ok,
                    "text": "keep me",
                    "chunk_id": f"c-{pid}",
                },
            )
            for pid, vid, ok in points
        ],
    )


def _states() -> list[VersionReview]:
    # ready: no flagged unit -> must be visible. review: one flagged unit -> must stay hidden.
    return [
        VersionReview(READY_VID, "news.txt.txt", "ready", flagged_units=0, total_units=2),
        VersionReview(REVIEW_VID, "TARANIS.md", "needs_review", flagged_units=1, total_units=2),
    ]


POINTS = [
    (P1, READY_VID, False),
    (P2, READY_VID, False),
    (P3, READY_VID, True),
    (P4, REVIEW_VID, False),
    (P5, REVIEW_VID, True),
]


def test_manifest_lists_only_the_stale_points() -> None:
    client = _client()
    _seed(client, "c", POINTS)
    manifest = build_manifest(client, "c", _states())
    rows = {r["version_id"]: r for r in manifest["versions"]}
    assert set(rows[READY_VID]["point_ids_to_repair"]) == {P1, P2}
    assert rows[READY_VID]["expected_review_ok"] is True
    assert set(rows[REVIEW_VID]["point_ids_to_repair"]) == {P5}
    assert rows[REVIEW_VID]["expected_review_ok"] is False
    assert manifest["summary"]["points_needing_repair"] == 3
    # Dry run changes nothing.
    assert index_review_state(client, "c", _states())[0].wrong_points == 2


def test_apply_is_scoped_idempotent_and_restorable(tmp_path: Path) -> None:
    client = _client()
    _seed(client, "c", POINTS)
    backup = tmp_path / "backup.json"
    out = apply_repair(client, "c", _states(), backup)
    assert out["points_updated"] == 3
    assert out["remaining_wrong_points"] == 0
    payloads = {
        str(p.id): p.payload
        for p in client.scroll("c", limit=10, with_payload=True)[0]  # type: ignore[attr-defined]
    }
    assert payloads[P1]["review_ok"] is True and payloads[P2]["review_ok"] is True
    assert payloads[P4]["review_ok"] is False and payloads[P5]["review_ok"] is False
    # Nothing but review_ok changed.
    assert payloads[P1]["text"] == "keep me" and payloads[P1]["chunk_id"] == f"c-{P1}"
    # Idempotent: a second run has nothing to do.
    again = apply_repair(client, "c", _states(), tmp_path / "backup2.json")
    assert again["points_updated"] == 0
    assert again["remaining_wrong_points"] == 0
    # Restore puts the previous values back exactly.
    saved = json.loads(backup.read_text("utf-8"))
    assert saved["versions"][READY_VID]["expected_review_ok"] is True
    restored = restore_repair(client, "c", backup)
    assert restored["points_restored"] == 3
    after = index_review_state(client, "c", _states())
    assert {r.version_id: r.wrong_points for r in after} == {READY_VID: 2, REVIEW_VID: 1}


def test_set_review_ok_helper_targets_one_version() -> None:
    from app.retrieval.index import QdrantIndex

    client = _client()
    _seed(client, "c", POINTS)
    QdrantIndex(client, "alias", "c", 2).set_review_ok(uuid.UUID(READY_VID), True)
    rows = {r.version_id: r for r in index_review_state(client, "c", _states())}
    assert rows[READY_VID].wrong_points == 0
    assert rows[REVIEW_VID].wrong_points == 1  # untouched
