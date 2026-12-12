"""List DuckDB tables the app sees (read-only, through the app's own connector)."""
from pathlib import Path

from app.core.settings import get_settings
from app.tables.store import connect_readonly

s = get_settings()
path = Path(s.duckdb_path) if hasattr(s, "duckdb_path") else Path("/data/tables.duckdb")
print("duckdb path:", path, "exists:", path.exists())
con = connect_readonly([("main", path)])
try:
    rows = con.execute(
        "select table_name, table_type from information_schema.tables order by table_name"
    ).fetchall()
    print("tables:", rows)
    for (name, _typ) in rows:
        n = con.execute(f'select count(*) from main."{name}"').fetchone()[0]
        print(f"  {name}: {n} rows")
finally:
    con.close()
