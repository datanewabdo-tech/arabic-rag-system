"""Parse stage: normalise format, parse, and persist units (+ the 'direct' attempt)."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

from sqlalchemy import delete

from app.db.models import ExtractionAttempt, ExtractionPath, Unit, UnitType, VersionStatus
from app.ingestion.model import ParsedDocument, ParsedUnit
from app.ingestion.parsers.registry import parse_file
from app.ingestion.pipeline import StageContext
from app.ingestion.status import set_status
from app.services.storage import derived_prefix


def image_sink_for(ctx: StageContext):  # type: ignore[no-untyped-def]
    """Store extracted images under the version's derived prefix (content-addressed)."""
    prefix = derived_prefix(ctx.version.id)

    def sink(data: bytes, ext: str) -> str:
        key = f"{prefix}/images/{hashlib.sha256(data).hexdigest()[:20]}{ext.lower()}"
        if not ctx.storage.exists(key):
            ctx.storage.put_bytes(data, key)
        return key

    return sink


def unit_row(version_id: object, ordinal: int, u: ParsedUnit) -> Unit:
    """ORM row for a parsed unit."""
    return Unit(
        version_id=version_id,
        ordinal=ordinal,
        unit_type=UnitType(u.kind),
        page=u.page,
        slide=u.slide,
        sheet=u.sheet,
        heading_path=u.heading_path,
        line_start=u.line_start,
        line_end=u.line_end,
        markdown=u.markdown(),
        blocks=[b.model_dump(mode="json", exclude_none=True) for b in u.blocks],
        has_text_layer=u.has_text_layer,
        extraction_path=ExtractionPath.DIRECT if u.has_text_layer else ExtractionPath.NONE,
        quality_flags=dict(u.flags),
        needs_review=False,
        image_key=u.page_image_key,
    )


class ParseStage:
    """Turns the stored original into units."""

    name = "parse"

    def reset(self, ctx: StageContext) -> None:
        """Remove units (cascades to attempts/chunks) and derived files of this version."""
        ctx.session.execute(delete(Unit).where(Unit.version_id == ctx.version.id))
        ctx.storage.delete_prefix(derived_prefix(ctx.version.id))
        ctx.session.flush()

    def run(self, ctx: StageContext) -> None:
        """Parse the original and persist units. IngestionError -> version failed."""
        v = ctx.version
        set_status(v, VersionStatus.PARSING)
        src = ctx.storage.local_path(v.storage_key)
        work = Path(tempfile.mkdtemp(prefix=f"parse-{v.id}-"))
        try:
            # Work on a copy named like the upload: converters derive names from it.
            local = work / f"input.{v.file_type}"
            shutil.copyfile(src, local)
            doc: ParsedDocument = parse_file(
                local,
                v.file_type.lower(),
                ctx.settings,
                image_sink=image_sink_for(ctx),
                original_key=v.storage_key,
                work=work,
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)
        for i, u in enumerate(doc.units, start=1):
            row = unit_row(v.id, i, u)
            row.attempts.append(
                ExtractionAttempt(
                    path=ExtractionPath.DIRECT if u.has_text_layer else ExtractionPath.NONE,
                    engine=doc.engine,
                    text=u.plain_text(),
                    chosen=u.has_text_layer,
                    quality_flags={},
                    duration_ms=0,
                )
            )
            ctx.session.add(row)
        v.unit_count = len(doc.units)
        # Merge, never replace: registration-time provenance (e.g. the SSB source
        # metadata) must survive parsing.
        v.file_metadata = {
            **(v.file_metadata or {}),
            **doc.metadata,
            "warnings": doc.warnings,
            "engine": doc.engine,
        }
        ctx.stats["units"] += len(doc.units)
        ctx.session.flush()
