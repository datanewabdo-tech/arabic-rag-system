"""Documents: upload (single/bulk), status, preview (original vs extracted), re-process,
versions, visibility, delete. Read access follows document visibility (roles)."""

from __future__ import annotations

import io
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import DB, AppSettings, CurrentUser, User_, require
from app.api.services import Services
from app.db.models import (
    Chunk,
    Document,
    DocumentRole,
    DocumentVersion,
    IngestJob,
    PageRender,
    Role,
    Unit,
    User,
    VersionStatus,
)
from app.ingestion.fingerprint import STAGE_ORDER
from app.ingestion.stages.render import RENDERED
from app.services.audit import audit
from app.services.document_admin import (
    delete_document,
    mark_for_reprocess,
    restore_document,
    set_visibility,
    trash_document,
)
from app.services.documents import RegisterOutcome, ensure_roles, register_file

router = APIRouter(tags=["documents"])
Uploader = Annotated[CurrentUser, Depends(require("upload_document"))]
Updater = Annotated[CurrentUser, Depends(require("update_document"))]
Deleter = Annotated[CurrentUser, Depends(require("delete_document"))]
Visibility = Annotated[CurrentUser, Depends(require("set_document_visibility"))]


def services(request: Request) -> Services:
    """The app's service container."""
    svc: Services = request.app.state.services
    return svc


Svc = Annotated[Services, Depends(services)]


class VersionOut(BaseModel):
    """One version with its processing state."""

    id: uuid.UUID
    version_no: int
    file_name: str
    file_type: str
    size_bytes: int
    status: str
    status_reason: str | None
    is_latest: bool
    unit_count: int | None
    needs_review_units: int
    languages: list[str]
    created_at: datetime
    processed_at: datetime | None
    stage: str | None = None
    error: str | None = None


class DocumentOut(BaseModel):
    """A document with its latest (or newest) version."""

    id: uuid.UUID
    title: str
    roles: list[str]
    created_at: datetime
    updated_at: datetime
    versions_count: int
    latest: VersionOut | None
    newest: VersionOut | None


class DocumentDetail(DocumentOut):
    """A document with all versions."""

    versions: list[VersionOut]


class DocumentPage(BaseModel):
    """A page of documents."""

    items: list[DocumentOut]
    total: int


class UploadResult(BaseModel):
    """Outcome for one uploaded file."""

    file_name: str
    outcome: str
    document_id: uuid.UUID | None = None
    version_id: uuid.UUID | None = None
    version_no: int | None = None
    error: str | None = None


class VisibilityIn(BaseModel):
    """Roles that may see the document."""

    roles: list[str] = Field(min_length=1)


class TitleIn(BaseModel):
    """Rename a document."""

    title: str = Field(min_length=1, max_length=500)


class ReprocessIn(BaseModel):
    """Re-run processing from a stage (later stages re-run too)."""

    from_stage: str = "parse"


class UnitOut(BaseModel):
    """A page / slide / sheet / section for the preview (extracted text and quality)."""

    id: uuid.UUID
    ordinal: int
    unit_type: str
    page: int | None
    slide: int | None
    sheet: str | None
    heading_path: str | None
    extraction_path: str
    quality_score: float | None
    quality_flags: dict[str, Any]
    needs_review: bool
    has_image: bool
    markdown: str
    # text blocks with PDF-point boxes (PDF pages) for highlighting a cited passage
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    page_w_pt: float | None = None
    page_h_pt: float | None = None
    # set when the unit view is a rendered Office page: where to fetch the image, and the
    # indexes of the blocks that belong to the cited chunk(s)
    image_url: str | None = None
    highlight: list[int] | None = None


IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "bmp": "image/bmp",
    "gif": "image/gif",
    "webp": "image/webp",
}


# --------------------------------------------------------------------------- helpers
def can_see(cu: CurrentUser, doc: Document) -> bool:
    """Visibility: an allowed role, the document's uploader, or an admin permission.

    ``view_all_documents_admin`` covers every document;
    ``view_all_ssb_documents`` covers SSB documents only (same rule as the SSB
    retrieval corpus and the SSB structured queries).
    """
    return (
        cu.can("view_all_documents_admin")
        or (
            doc.document_key.startswith("ssb:")
            and cu.can("view_all_ssb_documents")
        )
        or doc.created_by == cu.id
        or bool({r.id for r in doc.roles} & set(cu.role_ids))
    )


def _doc_or_404(
    db: Session, cu: CurrentUser, doc_id: uuid.UUID, *, trashed: bool = False
) -> Document:
    """A visible document; trashed ones only when ``trashed`` (trash view, restore)."""
    doc = db.get(Document, doc_id)
    if doc is None or not can_see(cu, doc) or (doc.deleted_at is not None) != trashed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="document_not_found")
    return doc


def _version_or_404(db: Session, cu: CurrentUser, version_id: uuid.UUID) -> DocumentVersion:
    v = db.get(DocumentVersion, version_id)
    if v is None or not can_see(cu, v.document) or v.document.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="version_not_found")
    return v


def _version_out(db: Session, v: DocumentVersion) -> VersionOut:
    review = db.scalar(
        select(func.count()).where(Unit.version_id == v.id, Unit.needs_review.is_(True))
    )
    job = db.scalar(select(IngestJob).where(IngestJob.version_id == v.id))
    return VersionOut(
        id=v.id,
        version_no=v.version_no,
        file_name=v.file_name,
        file_type=v.file_type,
        size_bytes=v.size_bytes,
        status=v.status.value,
        status_reason=v.status_reason,
        is_latest=v.is_latest,
        unit_count=v.unit_count,
        needs_review_units=review or 0,
        languages=list(v.languages or []),
        created_at=v.created_at,
        processed_at=v.processed_at,
        stage=job.completed_stage if job else None,
        error=job.error if job else None,
    )


def _doc_out(db: Session, d: Document) -> DocumentOut:
    versions = list(d.versions)
    latest = next((v for v in versions if v.is_latest), None)
    newest = versions[-1] if versions else None
    return DocumentOut(
        id=d.id,
        title=d.title,
        roles=sorted(r.name for r in d.roles),
        created_at=d.created_at,
        updated_at=d.updated_at,
        versions_count=len(versions),
        latest=_version_out(db, latest) if latest else None,
        newest=_version_out(db, newest) if newest and newest is not latest else None,
    )


def _check_size(upload: UploadFile, settings: AppSettings) -> None:
    if upload.size is not None and upload.size > settings.upload_max_mb * 1024 * 1024:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, detail=f"file_too_large:{settings.upload_max_mb}"
        )


def _store_upload(
    db: Session,
    svc: Services,
    settings: AppSettings,
    upload: UploadFile,
    *,
    document_key: str,
    title: str,
    roles: list[str],
    uploader: uuid.UUID,
) -> UploadResult:
    name = Path(upload.filename or "upload").name
    _check_size(upload, settings)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        with path.open("wb") as fh:
            shutil.copyfileobj(upload.file, fh)
        if path.stat().st_size > settings.upload_max_mb * 1024 * 1024:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"file_too_large:{settings.upload_max_mb}",
            )
        if path.stat().st_size == 0:
            return UploadResult(file_name=name, outcome="rejected", error="empty_file")
        res = register_file(
            db, svc.storage, path, document_key=document_key, title=title, role_names=roles
        )
    doc = db.get(Document, res.document_id)
    if doc is not None and doc.created_by is None and res.outcome != RegisterOutcome.DUPLICATE:
        doc.created_by = uploader
    if res.outcome == RegisterOutcome.DUPLICATE and doc is not None and doc.deleted_at:
        return UploadResult(  # same file is in the trash: restore it instead
            file_name=name,
            outcome="in_trash",
            document_id=res.document_id,
            version_id=res.version_id,
            version_no=res.version_no,
        )
    return UploadResult(
        file_name=name,
        outcome=res.outcome.value,
        document_id=res.document_id,
        version_id=res.version_id,
        version_no=res.version_no,
    )


def _enqueue(svc: Services, db: Session, results: list[UploadResult]) -> None:
    db.commit()  # the worker must see the rows
    for r in results:
        if r.version_id and r.outcome != RegisterOutcome.DUPLICATE.value:
            svc.enqueue(r.version_id)


def _unit_render(db: Session, u: Unit) -> PageRender | None:
    """The rendered page of an Office unit (slide number, or approximate Word page)."""
    page_no = u.slide or u.page
    if page_no is None or u.version.file_type.lower() not in RENDERED:
        return None
    return db.scalar(
        select(PageRender).where(
            PageRender.version_id == u.version_id, PageRender.page_no == page_no
        )
    )


def _unit_out(u: Unit, db: Session | None = None) -> UnitOut:
    return UnitOut(
        id=u.id,
        ordinal=u.ordinal,
        unit_type=u.unit_type.value,
        page=u.page,
        slide=u.slide,
        sheet=u.sheet,
        heading_path=u.heading_path,
        extraction_path=u.extraction_path.value,
        quality_score=u.quality_score,
        quality_flags=dict(u.quality_flags or {}),
        needs_review=u.needs_review,
        has_image=bool(u.image_key)
        or u.version.file_type in IMAGE_TYPES
        or (db is not None and _unit_render(db, u) is not None),
        markdown=u.markdown,
        blocks=[
            {"kind": b.get("kind"), "text": b.get("text", ""), "bbox": b.get("bbox")}
            for b in (u.blocks or [])
            if b.get("text")
        ],
        page_w_pt=(u.quality_flags or {}).get("page_w_pt"),
        page_h_pt=(u.quality_flags or {}).get("page_h_pt"),
    )


# --------------------------------------------------------------------------- list / read
@router.get("/documents", response_model=DocumentPage)
def list_documents(
    db: DB,
    cu: User_,
    q: str | None = None,
    state: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> DocumentPage:
    """Documents the user can see (all of them with ``view_all_documents_admin``)."""
    stmt = select(Document).where(Document.deleted_at.is_(None))
    if not cu.can("view_all_documents_admin"):
        visible = [
            Document.created_by == cu.id,
            Document.id.in_(
                select(DocumentRole.document_id).where(DocumentRole.role_id.in_(cu.role_ids))
            ),
        ]
        if cu.can("view_all_ssb_documents"):
            visible.append(Document.document_key.like("ssb:%"))
        stmt = stmt.where(or_(*visible))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(
                Document.title.ilike(like),
                Document.id.in_(
                    select(DocumentVersion.document_id).where(DocumentVersion.file_name.ilike(like))
                ),
            )
        )
    if state:
        try:
            wanted = VersionStatus(state)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="bad_state") from exc
        stmt = stmt.where(
            Document.id.in_(
                select(DocumentVersion.document_id).where(DocumentVersion.status == wanted)
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    docs = db.scalars(
        stmt.order_by(Document.updated_at.desc()).limit(min(limit, 200)).offset(offset)
    )
    return DocumentPage(items=[_doc_out(db, d) for d in docs], total=total)


@router.get("/documents/{doc_id}", response_model=DocumentDetail)
def get_document(doc_id: uuid.UUID, db: DB, cu: User_) -> DocumentDetail:
    """One document with every version (404 if not visible)."""
    d = _doc_or_404(db, cu, doc_id)
    out = _doc_out(db, d)
    return DocumentDetail(
        **out.model_dump(), versions=[_version_out(db, v) for v in reversed(d.versions)]
    )


@router.get("/versions/{version_id}/units", response_model=list[UnitOut])
def version_units(version_id: uuid.UUID, db: DB, cu: User_) -> list[UnitOut]:
    """Extracted text per unit with quality, for the side-by-side preview."""
    v = _version_or_404(db, cu, version_id)
    return [_unit_out(u, db) for u in v.units]


@router.get("/versions/{version_id}/original")
def version_original(version_id: uuid.UUID, db: DB, cu: User_, svc: Svc) -> FileResponse:
    """The uploaded file."""
    v = _version_or_404(db, cu, version_id)
    path = svc.storage.local_path(v.storage_key)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="file_missing")
    return FileResponse(path, filename=v.file_name)


@router.get("/units/{unit_id}/image")
def unit_image(unit_id: uuid.UUID, db: DB, cu: User_, svc: Svc) -> Response:
    """Rendered page / slide image (what the citation opens)."""
    u = db.get(Unit, unit_id)
    if u is None or not can_see(cu, u.version.document) or u.version.document.deleted_at:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_not_found")
    if u.image_key:
        path, media = svc.storage.local_path(u.image_key), "image/png"
    elif (r := _unit_render(db, u)) is not None:  # Office unit: its rendered page / slide
        path, media = svc.storage.local_path(r.image_key), "image/png"
    elif u.version.file_type in IMAGE_TYPES:  # an image document: the original is the page
        path, media = (
            svc.storage.local_path(u.version.storage_key),
            IMAGE_TYPES[u.version.file_type],
        )
    else:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_not_found")
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_missing")
    if media in ("image/tiff", "image/bmp"):  # browsers can't show these: send PNG
        from PIL import Image

        buf = io.BytesIO()
        with Image.open(path) as im:
            im.convert("RGB").save(buf, format="PNG")
        return Response(buf.getvalue(), media_type="image/png")
    return FileResponse(path, media_type=media)


def _render_out(r: PageRender, unit: Unit | None, highlight: list[int] | None) -> UnitOut:
    return UnitOut(
        id=unit.id if unit else uuid.UUID(int=r.id),
        ordinal=unit.ordinal if unit else r.page_no,
        unit_type="page",
        page=r.page_no,
        slide=unit.slide if unit else None,
        sheet=None,
        heading_path=unit.heading_path if unit else None,
        extraction_path=unit.extraction_path.value if unit else "direct",
        quality_score=unit.quality_score if unit else None,
        quality_flags=dict(unit.quality_flags or {}) if unit else {},
        needs_review=unit.needs_review if unit else False,
        has_image=True,
        # the parser's text (logical order); the PDF lines below are only for the boxes
        markdown=unit.markdown if unit else "\n".join(b["text"] for b in r.blocks),
        blocks=[{"kind": "line", "text": b["text"], "bbox": b["bbox"]} for b in r.blocks],
        page_w_pt=r.width_pt,
        page_h_pt=r.height_pt,
        image_url=f"/renders/{r.id}/image",
        highlight=highlight,
    )


def _locate_rendered(db: Session, v: DocumentVersion, chunk_ids: list[str]) -> UnitOut | None:
    """The rendered page of the first mapped chunk, highlighting every cited chunk on it."""
    ids = []
    for c in chunk_ids[:20]:
        try:
            ids.append(uuid.UUID(c))
        except ValueError:
            continue
    chunks = [
        c
        for c in db.scalars(select(Chunk).where(Chunk.id.in_(ids), Chunk.version_id == v.id))
        if c.render_page is not None
    ]
    if not chunks:
        return None
    chunks.sort(key=lambda c: ids.index(c.id))
    page_no = chunks[0].render_page
    r = db.scalar(
        select(PageRender).where(PageRender.version_id == v.id, PageRender.page_no == page_no)
    )
    if r is None:
        return None
    lines = sorted({i for c in chunks if c.render_page == page_no for i in (c.render_blocks or [])})
    unit = db.get(Unit, chunks[0].unit_id) if chunks[0].unit_id else None
    return _render_out(r, unit, lines)


@router.get("/renders/{render_id}/image")
def render_image(render_id: int, db: DB, cu: User_, svc: Svc) -> FileResponse:
    """A rendered Office page."""
    r = db.get(PageRender, render_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_not_found")
    v = db.get(DocumentVersion, r.version_id)
    if v is None or not can_see(cu, v.document) or v.document.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_not_found")
    path = svc.storage.local_path(r.image_key)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="image_missing")
    return FileResponse(path, media_type="image/png")


@router.get("/versions/{version_id}/locate", response_model=UnitOut)
def locate_unit(
    version_id: uuid.UUID,
    db: DB,
    cu: User_,
    page: int | None = None,
    slide: int | None = None,
    sheet: str | None = None,
    chunk: Annotated[list[str] | None, Query()] = None,
) -> UnitOut:
    """The unit a citation points at.

    With ``chunk`` ids (Office documents), the rendered page holding those chunks, with
    their lines to highlight; otherwise (or if they are not mapped) the page / slide /
    sheet unit of the version (extracted-text view for formats without page images).
    """
    v = _version_or_404(db, cu, version_id)
    if chunk:
        rendered = _locate_rendered(db, v, chunk)
        if rendered is not None:
            return rendered
    for u in v.units:
        if (
            (page is not None and u.page == page)
            or (slide is not None and u.slide == slide)
            or (sheet is not None and u.sheet == sheet)
        ):
            return _unit_out(u, db)
    if v.units and page is None and slide is None and sheet is None:
        return _unit_out(v.units[0], db)  # whole-file sources (text, single image)
    raise HTTPException(status.HTTP_404_NOT_FOUND, detail="unit_not_found")


# --------------------------------------------------------------------------- write
@router.post("/documents", response_model=list[UploadResult], status_code=status.HTTP_201_CREATED)
def upload_documents(
    db: DB,
    settings: AppSettings,
    svc: Svc,
    cu: Uploader,
    files: Annotated[list[UploadFile], File()],
    roles: Annotated[list[str] | None, Form()] = None,
) -> list[UploadResult]:
    """Upload one or more files as new documents (bulk upload). Processing is queued."""
    role_names = roles or list(settings.default_document_roles)
    if (
        not cu.can("set_document_visibility")
        and roles
        and set(roles) != set(settings.default_document_roles)
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="permission_denied")
    try:
        ensure_roles(db, role_names, create=False)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"unknown_roles:{exc}"
        ) from exc
    results = []
    for f in files:
        name = Path(f.filename or "upload").name
        res = _store_upload(
            db,
            svc,
            settings,
            f,
            document_key=f"upload/{uuid.uuid4()}",
            title=name,
            roles=role_names,
            uploader=cu.id,
        )
        results.append(res)
        audit(
            db,
            "document_uploaded",
            user=cu.user,
            target_type="document",
            target_id=res.document_id,
            details={"file": name, "outcome": res.outcome, "roles": role_names},
        )
    _enqueue(svc, db, results)
    return results


@router.post(
    "/documents/{doc_id}/versions",
    response_model=UploadResult,
    status_code=status.HTTP_201_CREATED,
)
def upload_version(
    doc_id: uuid.UUID,
    db: DB,
    settings: AppSettings,
    svc: Svc,
    cu: Uploader,
    file: Annotated[UploadFile, File()],
) -> UploadResult:
    """Replace a document with a new version (it becomes latest once processed)."""
    d = _doc_or_404(db, cu, doc_id)
    res = _store_upload(
        db,
        svc,
        settings,
        file,
        document_key=d.document_key,
        title=d.title,
        roles=sorted(r.name for r in d.roles),
        uploader=cu.id,
    )
    if res.outcome == RegisterOutcome.DUPLICATE.value and res.document_id != d.id:
        res.error = "identical_file_belongs_to_another_document"
    audit(
        db,
        "document_version_uploaded",
        user=cu.user,
        target_type="document",
        target_id=d.id,
        details={"file": res.file_name, "outcome": res.outcome, "version": res.version_no},
    )
    _enqueue(svc, db, [res])
    return res


@router.patch("/documents/{doc_id}", response_model=DocumentOut)
def rename_document(doc_id: uuid.UUID, body: TitleIn, db: DB, cu: Updater) -> DocumentOut:
    """Change the title."""
    d = _doc_or_404(db, cu, doc_id)
    before = d.title
    d.title = body.title
    audit(
        db,
        "document_renamed",
        user=cu.user,
        target_type="document",
        target_id=d.id,
        details={"before": before, "after": body.title},
    )
    db.flush()
    return _doc_out(db, d)


@router.put("/documents/{doc_id}/visibility", response_model=DocumentOut)
def change_visibility(
    doc_id: uuid.UUID, body: VisibilityIn, db: DB, svc: Svc, cu: Visibility
) -> DocumentOut:
    """Set the roles that may see the document; chunk payloads are updated too."""
    d = _doc_or_404(db, cu, doc_id)
    roles = list(db.scalars(select(Role).where(Role.name.in_(body.roles))))
    missing = sorted(set(body.roles) - {r.name for r in roles})
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"unknown_roles:{missing}"
        )
    before, after = set_visibility(db, svc.index(), d, roles)
    audit(
        db,
        "document_visibility_changed",
        user=cu.user,
        target_type="document",
        target_id=d.id,
        details={"before": before, "after": after},
    )
    return _doc_out(db, d)


class TrashedOut(DocumentOut):
    """A document in the trash, with when it will be purged."""

    deleted_at: datetime
    purge_at: datetime
    deleted_by: str | None


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_document(
    doc_id: uuid.UUID,
    db: DB,
    settings: AppSettings,
    svc: Svc,
    cu: Deleter,
    permanent: bool = False,
) -> None:
    """Delete a document.

    ``DOCUMENT_DELETE_MODE=hard``: removed at once with everything derived from it.
    ``trash``: hidden from search at once and restorable for ``TRASH_RETENTION_DAYS``;
    ``permanent=true`` on a trashed document empties it from the trash now.
    """
    d = _doc_or_404(db, cu, doc_id, trashed=permanent)
    title, files = d.title, [v.file_name for v in d.versions]
    if settings.document_delete_mode == "trash" and not permanent:
        trash_document(db, svc.index(), d, cu.id)
        audit(
            db,
            "document_trashed",
            user=cu.user,
            target_type="document",
            target_id=doc_id,
            details={
                "title": title,
                "files": files,
                "retention_days": settings.trash_retention_days,
            },
        )
        return
    n = delete_document(db, svc.storage, svc.index(), d)
    audit(
        db,
        "document_deleted",
        user=cu.user,
        target_type="document",
        target_id=doc_id,
        details={"title": title, "files": files, "versions": n, "from_trash": permanent},
    )


@router.get("/documents-trash", response_model=list[TrashedOut])
def trash(db: DB, settings: AppSettings, cu: Deleter) -> list[TrashedOut]:
    """Trashed documents the user can see, oldest first."""
    rows = db.scalars(
        select(Document).where(Document.deleted_at.is_not(None)).order_by(Document.deleted_at)
    )
    out = []
    for d in rows:
        if not can_see(cu, d) or d.deleted_at is None:
            continue
        by = db.get(User, d.deleted_by) if d.deleted_by else None
        out.append(
            TrashedOut(
                **_doc_out(db, d).model_dump(),
                deleted_at=d.deleted_at,
                purge_at=d.deleted_at + timedelta(days=settings.trash_retention_days),
                deleted_by=by.username if by else None,
            )
        )
    return out


@router.post("/documents/{doc_id}/restore", response_model=DocumentOut)
def restore(doc_id: uuid.UUID, db: DB, svc: Svc, cu: Deleter) -> DocumentOut:
    """Bring a trashed document back (searchable again with its previous visibility)."""
    d = _doc_or_404(db, cu, doc_id, trashed=True)
    restore_document(db, svc.index(), d)
    audit(
        db,
        "document_restored",
        user=cu.user,
        target_type="document",
        target_id=d.id,
        details={"title": d.title},
    )
    return _doc_out(db, d)


@router.post("/versions/{version_id}/reprocess", response_model=VersionOut)
def reprocess_version(
    version_id: uuid.UUID, body: ReprocessIn, db: DB, svc: Svc, cu: Updater
) -> VersionOut:
    """Queue re-processing from ``from_stage`` (one of the pipeline stages)."""
    v = _version_or_404(db, cu, version_id)
    if body.from_stage not in STAGE_ORDER:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"stage_one_of:{list(STAGE_ORDER)}"
        )
    mark_for_reprocess(db, v, body.from_stage)
    audit(
        db,
        "document_reprocessed",
        user=cu.user,
        target_type="version",
        target_id=v.id,
        details={"from_stage": body.from_stage, "file": v.file_name},
    )
    db.commit()
    svc.enqueue(v.id)
    return _version_out(db, v)


@router.get("/stages", response_model=list[str])
def stages(_: User_) -> list[str]:
    """Pipeline stage names (for the re-process menu)."""
    return list(STAGE_ORDER)
