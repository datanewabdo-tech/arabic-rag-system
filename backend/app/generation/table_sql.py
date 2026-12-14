"""table_calc route: text-to-SQL over the tables the user may read (CLAUDE.md §7).

Safety (the SQL comes from an LLM):
* Only tables of **latest** versions of documents the user's roles may read are attached;
  each is exposed as a view named by its registry name. Nothing else exists in the
  connection.
* The query must be one SELECT/WITH statement, contain no forbidden keyword, and reference
  only whitelisted tables (DuckDB's own parser lists the referenced tables).
* External access is disabled after attaching; results are capped at ``ROW_LIMIT`` rows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import duckdb
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentRole, DocumentVersion, TableRecord
from app.services.storage import Storage
from app.tables.extract import STRUCTURE_MIN
from app.tables.store import _q

ROW_LIMIT = 200
_FORBIDDEN = re.compile(
    r"\b(attach|detach|copy|install|load|pragma|create|insert|update|delete|drop|alter|"
    r"export|import|call|set|reset|checkpoint|vacuum|use|grant|truncate|read_\w+|glob)\b",
    re.IGNORECASE,
)


class SQLRejected(ValueError):
    """The generated SQL failed validation."""


@dataclass
class PermittedTable:
    """One table the user may query."""

    name: str  # view name exposed to the LLM (registry name)
    local: str  # table name inside the version's DuckDB file
    version_id: str
    file_name: str
    sheet: str | None
    page: int | None
    schema: str
    structure_score: float | None = None


def permitted_tables(
    session: Session,
    role_ids: list[int],
    version_ids: list[str] | None = None,
    *,
    include_unreliable: bool = False,
) -> list[PermittedTable]:
    """Tables of latest versions readable by ``role_ids`` (optionally of given versions).

    Structurally unreliable tables are excluded unless ``include_unreliable``:
    the caller may still want to know that the question points at one (to fall
    back to text instead of aggregating misaligned values).
    """
    q = (
        select(TableRecord, DocumentVersion)
        .join(DocumentVersion, DocumentVersion.id == TableRecord.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(DocumentRole, DocumentRole.document_id == Document.id)
        .where(
            DocumentVersion.is_latest.is_(True),
            DocumentRole.role_id.in_(role_ids),
            Document.deleted_at.is_(None),  # trashed documents are out of answers at once
        )
    )
    if not include_unreliable:
        # Structurally damaged tables (merged years, collapsed rows) must never
        # be aggregated: their values are misaligned even though text exists.
        q = q.where(
            or_(TableRecord.structure_score.is_(None), TableRecord.structure_score >= STRUCTURE_MIN)
        )
    out: dict[str, PermittedTable] = {}
    for t, v in session.execute(q).all():
        if version_ids is not None and str(v.id) not in version_ids:
            continue
        local = t.duckdb_table.split("_", 1)[1]
        out[t.duckdb_table] = PermittedTable(
            t.duckdb_table,
            local,
            str(v.id),
            v.file_name,
            t.sheet,
            t.page,
            t.schema_description.replace(f'Table "{local}"', f'Table "{t.duckdb_table}"', 1),
            t.structure_score,
        )
    return list(out.values())


def validate(sql: str, allowed: set[str]) -> str:
    """Return the cleaned query or raise SQLRejected."""
    s = sql.strip().rstrip(";").strip()
    if ";" in s:
        raise SQLRejected("more than one statement")
    if not re.match(r"(?is)^\s*(select|with)\b", s):
        raise SQLRejected("not a SELECT query")
    if m := _FORBIDDEN.search(s):
        raise SQLRejected(f"forbidden keyword: {m.group(1)}")
    try:
        referenced = {t.split(".")[-1].strip('"') for t in duckdb.get_table_names(s)}
    except duckdb.Error as exc:
        raise SQLRejected(f"unparsable SQL: {str(exc)[:200]}") from exc
    if extra := referenced - allowed:
        raise SQLRejected(f"tables not allowed: {sorted(extra)}")
    return s


def run_sql(storage: Storage, tables: list[PermittedTable], sql: str) -> dict[str, Any]:
    """Execute validated SQL over the permitted tables only; return columns and rows."""
    allowed = {t.name for t in tables}
    clean = validate(sql, allowed)
    con = duckdb.connect(":memory:")
    try:
        attached: dict[str, str] = {}
        for t in tables:
            if t.version_id not in attached:
                alias = f"v{len(attached)}"
                db = storage.local_path(_duckdb_key(t.version_id))
                con.execute(f"ATTACH {_q(str(db))} AS {_q(alias)} (READ_ONLY)")
                attached[t.version_id] = alias
            alias = attached[t.version_id]
            con.execute(f"CREATE VIEW {_q(t.name)} AS SELECT * FROM {_q(alias)}.{_q(t.local)}")
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        cur = con.execute(f"SELECT * FROM ({clean}) AS q LIMIT {ROW_LIMIT}")
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchall()
        return {"sql": clean, "columns": cols, "rows": rows}
    finally:
        con.close()


def _duckdb_key(version_id: str) -> str:
    from uuid import UUID

    from app.ingestion.stages.tables import duckdb_key

    return duckdb_key(UUID(version_id))


def format_result(res: dict[str, Any], max_rows: int = 50) -> str:
    """Result table as text for the answer prompt.

    Up to 3 rows are written as ``column = value`` pairs, one row per line, so a column
    named like a value (a year such as "2025") cannot be read as the result itself.
    """
    if len(res["rows"]) <= 3:
        return (
            "\n".join(
                "; ".join(
                    f"{c} = {'' if v is None else v}"
                    for c, v in zip(res["columns"], r, strict=True)
                )
                for r in res["rows"]
            )
            or "(no rows)"
        )
    lines = [" | ".join(str(c) for c in res["columns"])]
    for r in res["rows"][:max_rows]:
        lines.append(" | ".join("" if v is None else str(v) for v in r))
    if len(res["rows"]) > max_rows:
        lines.append(f"... ({len(res['rows'])} rows)")
    return "\n".join(lines)
