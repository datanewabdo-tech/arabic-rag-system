"""Phase 2.8 read-only data inspection: SSB structured tables, identifiers, coverage.

Writes nothing. Prints one JSON object (limited identifier samples only).
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import duckdb
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import get_engine

MMSI_RE = re.compile(r"^\d{9}$")
IMO_RE = re.compile(r"^\d{7}$")
NAME_COLS = {"name", "ship", "vessel_name", "vessel", "ship_name", "shipname"}
MMSI_COLS = {"mmsi", "ais_mmsi"}
IMO_COLS = {"imo", "ais_imo"}
KEY_COLS = {"vessel_key", "key"}


def digits(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    if s.lower() in {"", "none", "null", "nan", "-"}:
        return None
    return s


def imo_valid(value: str) -> bool:
    if not IMO_RE.match(value):
        return False
    d = [int(c) for c in value]
    return d[6] == sum(d[i] * (7 - i) for i in range(6)) % 10


def profile_con(con: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    out = []
    tables = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
    for table in tables:
        cols = con.execute(f'DESCRIBE "{table}"').fetchall()
        n = con.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
        info: dict[str, Any] = {"table": table, "rows": int(n), "columns": []}
        for row in cols:
            name, typ = row[0], row[1]
            nn, nd = con.execute(
                f'SELECT count("{name}"), count(DISTINCT "{name}") FROM "{table}"'
            ).fetchone()
            col: dict[str, Any] = {"name": name, "type": typ, "non_null": int(nn), "distinct": int(nd)}
            samples = [
                r[0]
                for r in con.execute(
                    f'SELECT DISTINCT "{name}" FROM "{table}" WHERE "{name}" IS NOT NULL LIMIT 3'
                ).fetchall()
            ]
            col["samples"] = [str(s)[:60] for s in samples]
            low = name.lower()
            if low in MMSI_COLS or (samples and all(digits(s) and MMSI_RE.match(digits(s) or "") for s in samples)):
                vals = [
                    digits(r[0])
                    for r in con.execute(f'SELECT DISTINCT "{name}" FROM "{table}"').fetchall()
                ]
                good = [v for v in vals if v and MMSI_RE.match(v)]
                col["mmsi"] = {
                    "distinct": len({v for v in vals if v}),
                    "valid": len(good),
                    "invalid": len([v for v in vals if v and not MMSI_RE.match(v)]),
                }
            if low in IMO_COLS or (samples and all(digits(s) and IMO_RE.match(digits(s) or "") for s in samples)):
                vals = [
                    digits(r[0])
                    for r in con.execute(f'SELECT DISTINCT "{name}" FROM "{table}"').fetchall()
                ]
                col["imo"] = {
                    "distinct": len({v for v in vals if v}),
                    "valid_check_digit": len([v for v in vals if v and imo_valid(v)]),
                    "invalid": len([v for v in vals if v and not imo_valid(v)]),
                }
            info["columns"].append(col)
        out.append(info)
    return out


def main() -> int:
    s = Settings()
    engine = get_engine(s)
    root = s.storage_root
    out: dict[str, Any] = {}
    with engine.connect() as c:
        out["registry"] = {
            "ssb_documents": c.execute(
                text("SELECT count(*) FROM documents WHERE document_key LIKE 'ssb:%' AND deleted_at IS NULL")
            ).scalar(),
            "ssb_versions": c.execute(
                text(
                    "SELECT count(*) FROM document_versions dv JOIN documents d ON d.id=dv.document_id "
                    "WHERE d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL"
                )
            ).scalar(),
            "ssb_chunks": c.execute(
                text(
                    "SELECT count(*) FROM chunks ch JOIN document_versions dv ON dv.id=ch.version_id "
                    "JOIN documents d ON d.id=dv.document_id "
                    "WHERE d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL"
                )
            ).scalar(),
            "chunk_kinds": [
                list(r)
                for r in c.execute(
                    text(
                        "SELECT ch.kind, count(*) FROM chunks ch "
                        "JOIN document_versions dv ON dv.id=ch.version_id "
                        "JOIN documents d ON d.id=dv.document_id "
                        "WHERE d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL "
                        "GROUP BY ch.kind ORDER BY ch.kind"
                    )
                ).all()
            ],
            "mentions_in_chunks": {
                "chunks_with_9_digit_number": c.execute(
                    text(
                        "SELECT count(*) FROM chunks ch JOIN document_versions dv ON dv.id=ch.version_id "
                        "JOIN documents d ON d.id=dv.document_id WHERE d.document_key LIKE 'ssb:%' "
                        "AND d.deleted_at IS NULL AND ch.text ~ '[0-9]{9}'"
                    )
                ).scalar(),
                "chunks_with_imo_label": c.execute(
                    text(
                        "SELECT count(*) FROM chunks ch JOIN document_versions dv ON dv.id=ch.version_id "
                        "JOIN documents d ON d.id=dv.document_id WHERE d.document_key LIKE 'ssb:%' "
                        "AND d.deleted_at IS NULL AND ch.text ~* 'imo[^0-9]{0,4}[0-9]{7}'"
                    )
                ).scalar(),
            },
            "documents_by_family": [
                list(r)
                for r in c.execute(
                    text(
                        "SELECT split_part(document_key, ':', 2), count(*) FROM documents "
                        "WHERE document_key LIKE 'ssb:%' AND deleted_at IS NULL "
                        "GROUP BY 1 ORDER BY 2 DESC"
                    )
                ).all()
            ],
            "table_records": [
                {
                    "document_key": r[0],
                    "file_name": r[1],
                    "version_id": str(r[2]),
                    "duckdb_table": r[3],
                    "sheet": r[4],
                    "row_count": r[5],
                    "columns": len(r[6] or []),
                    "structure_score": r[7],
                    "structure_flags": r[8],
                }
                for r in c.execute(
                    text(
                        "SELECT d.document_key, dv.file_name, dv.id, t.duckdb_table, t.sheet, "
                        "t.row_count, t.columns, t.structure_score, t.structure_flags FROM tables t "
                        "JOIN document_versions dv ON dv.id=t.version_id "
                        "JOIN documents d ON d.id=dv.document_id "
                        "WHERE d.document_key LIKE 'ssb:%' AND d.deleted_at IS NULL "
                        "ORDER BY d.document_key, t.id"
                    )
                ).all()
            ],
        }

    per_doc: list[dict[str, Any]] = []
    for rec in out["registry"]["table_records"]:
        path = root / "derived" / rec["version_id"] / "tables.duckdb"
        if not path.exists():
            per_doc.append({**rec, "error": "duckdb file missing"})
            continue
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{path.as_posix()}' AS v (READ_ONLY)")
            tables = [r[0] for r in con.execute("SHOW TABLES FROM v").fetchall()]
            prof = []
            for t in tables:
                con.execute(f'CREATE VIEW "{t}" AS SELECT * FROM v."{t}"')
            prof = profile_con(con)
        finally:
            con.close()
        per_doc.append({**rec, "duckdb_tables": prof})
    out["structured_tables"] = per_doc

    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
