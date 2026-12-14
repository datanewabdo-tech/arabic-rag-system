"""Tables stage: typed tables from every sheet / document table into DuckDB + registry."""

from __future__ import annotations

from sqlalchemy import delete, select

from app.db.models import TableRecord, Unit
from app.ingestion.pipeline import StageContext
from app.services.storage import derived_prefix
from app.tables.extract import TypedTable, detect_tables, schema_description
from app.tables.store import write_tables


def duckdb_key(version_id: object) -> str:
    """Storage key of a version's DuckDB file."""
    return f"{derived_prefix(version_id)}/tables.duckdb"


class TablesStage:
    """Detects headers/types, writes DuckDB, annotates table blocks with their table name."""

    name = "tables"

    def reset(self, ctx: StageContext) -> None:
        """Drop registry rows; the DuckDB file is rewritten by run()."""
        ctx.session.execute(delete(TableRecord).where(TableRecord.version_id == ctx.version.id))
        ctx.session.flush()

    def run(self, ctx: StageContext) -> None:
        """Process table/chart blocks of readable units."""
        v = ctx.version
        units = ctx.session.scalars(
            select(Unit).where(Unit.version_id == v.id).order_by(Unit.ordinal)
        ).all()
        out: list[tuple[str, TypedTable]] = []
        source_name = v.file_name
        for u in units:
            if u.needs_review:
                continue  # never build tables from unreadable units
            blocks = [dict(b) for b in u.blocks]
            new_blocks = []
            k = 0
            bad_flags: list[str] = []
            for b in blocks:
                new_blocks.append(b)
                if b.get("kind") not in ("table", "chart") or not b.get("rows"):
                    continue
                hint = int(b.get("header_rows") or 0)
                tables, free_text = detect_tables(b["rows"], header_rows_hint=hint)
                names = []
                for t in tables:
                    k += 1
                    name = f"u{u.ordinal}_t{k}"
                    where = (
                        f"sheet '{u.sheet}'"
                        if u.sheet
                        else f"page {u.page}"
                        if u.page
                        else f"slide {u.slide}"
                        if u.slide
                        else u.heading_path or "document"
                    )
                    desc = schema_description(t, name=name, source=f"{source_name}, {where}")
                    ctx.session.add(
                        TableRecord(
                            version_id=v.id,
                            unit_id=u.id,
                            duckdb_table=f"{v.id.hex[:12]}_{name}",
                            sheet=u.sheet,
                            page=u.page,
                            header_rows=len(t.header_rows),
                            columns=[
                                {"name": c, "type": ty}
                                for c, ty in zip(t.columns, t.types, strict=True)
                            ],
                            schema_description=desc,
                            row_count=len(t.rows),
                            structure_score=t.structure_score,
                            structure_flags=t.structure_flags,
                        )
                    )
                    bad_flags.extend(f for f in t.structure_flags if f not in bad_flags)
                    out.append((name, t))
                    names.append(
                        {
                            "table": name,
                            "columns": t.columns,
                            "first_data_row": t.first_data_row,
                            "header_rows": len(t.header_rows),
                            "caption": t.caption,
                            "structure_score": t.structure_score,
                            "structure_flags": t.structure_flags,
                        }
                    )
                b["tables"] = names
                for text in free_text:
                    new_blocks.append({"kind": "paragraph", "text": text})
            u.blocks = new_blocks
            if bad_flags:
                # The page text may be fine while a table on it is not: flag the unit
                # (shown in admin and in answer warnings) and lower its quality so it
                # is never presented as fully reliable.
                u.quality_flags = {**(u.quality_flags or {}), "table_structure": bad_flags}
                u.quality_score = min(float(u.quality_score or 1.0), 0.49)
                ctx.stats["tables_unreliable"] += 1
        if out:
            write_tables(ctx.storage.local_path(duckdb_key(v.id)), out)
        ctx.stats["tables"] += len(out)
        ctx.session.flush()
