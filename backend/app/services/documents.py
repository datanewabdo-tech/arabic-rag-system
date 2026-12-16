"""Registering uploaded files: SHA-256 duplicate check, versioning, visibility."""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentVersion, Role, VersionStatus
from app.services.storage import Storage, original_key, sha256_file


class RegisterOutcome(enum.StrEnum):
    """What happened to an upload."""

    NEW_DOCUMENT = "new_document"
    NEW_VERSION = "new_version"
    DUPLICATE = "duplicate"


@dataclass(frozen=True)
class RegisterResult:
    """Result of :func:`register_file`."""

    outcome: RegisterOutcome
    version_id: uuid.UUID
    document_id: uuid.UUID
    version_no: int


def ensure_roles(session: Session, names: list[str], *, create: bool) -> list[Role]:
    """Look up roles by name; optionally create missing ones (seeding / eval mode)."""
    found = {r.name: r for r in session.scalars(select(Role).where(Role.name.in_(names)))}
    missing = [n for n in names if n not in found]
    if missing and not create:
        raise ValueError(f"unknown roles: {missing}")
    for name in missing:
        role = Role(name=name, description="")
        session.add(role)
        found[name] = role
    session.flush()
    return [found[n] for n in names]


def register_file(
    session: Session,
    storage: Storage,
    path: Path,
    *,
    document_key: str,
    title: str,
    role_names: list[str],
    create_roles: bool = False,
    file_metadata: dict[str, Any] | None = None,
) -> RegisterResult:
    """Store an upload and create a document version.

    * Same SHA-256 as an existing version -> ``DUPLICATE`` (nothing new is stored/indexed).
    * Existing ``document_key`` -> new version (``is_latest`` flips only when the new
      version has finished processing, so answers never come from a half-indexed version).
    * Otherwise a new document. Visibility roles are set on the document.
    """
    sha = sha256_file(path)
    dup = session.scalar(select(DocumentVersion).where(DocumentVersion.sha256 == sha))
    if dup is not None:
        return RegisterResult(RegisterOutcome.DUPLICATE, dup.id, dup.document_id, dup.version_no)

    roles = ensure_roles(session, role_names, create=create_roles)
    doc = session.scalar(select(Document).where(Document.document_key == document_key))
    outcome = RegisterOutcome.NEW_VERSION
    if doc is None:
        doc = Document(document_key=document_key, title=title)
        session.add(doc)
        outcome = RegisterOutcome.NEW_DOCUMENT
    doc.title = title
    doc.roles = roles
    session.flush()
    last = session.scalar(
        select(func.max(DocumentVersion.version_no)).where(DocumentVersion.document_id == doc.id)
    )
    key = storage.put_file(path, original_key(sha, path.suffix))
    version = DocumentVersion(
        document_id=doc.id,
        version_no=(last or 0) + 1,
        file_name=path.name,
        file_type=path.suffix.lower().lstrip("."),
        sha256=sha,
        size_bytes=path.stat().st_size,
        storage_key=key,
        status=VersionStatus.UPLOADED,
        is_latest=False,
        file_metadata=dict(file_metadata or {}),
    )
    session.add(version)
    session.flush()
    return RegisterResult(outcome, version.id, doc.id, version.version_no)


def promote_to_latest(session: Session, version: DocumentVersion) -> list[uuid.UUID]:
    """Make ``version`` the latest of its document; return the ids of demoted versions."""
    demoted = list(
        session.scalars(
            select(DocumentVersion).where(
                DocumentVersion.document_id == version.document_id,
                DocumentVersion.id != version.id,
                DocumentVersion.is_latest.is_(True),
            )
        )
    )
    for old in demoted:
        old.is_latest = False
    version.is_latest = True
    session.flush()
    return [v.id for v in demoted]
