"""Print the schema and row count of the SSB structured source tables.

    python eval/ssb/question_bank/inspect_tables.py

Reads the DuckDB files directly (version ids from the document registry).
"""

from __future__ import annotations

import duckdb

VERSIONS = {
    "fixes": "abc7f456-b14a-45cd-8c94-59441465da68",
    "vessel-events": "7132e8e1-d815-4ee0-900d-6e91d76b916e",
    "tracked-vessels": "6ca96211-bc5d-4794-8bbb-7cf4f30cc3d4",
    "ship-sightings": "bef88265-fe8a-4e27-b221-6e22c534d5c7",
    "ais-contacts": "62269dcc-e4f1-4380-9e84-38552a653081",
    "area-contacts": "05c07982-54b0-4ba2-afdd-e7467285fe79",
    "screening-state": "2790238c-fa98-4068-8888-98f98dc24b76",
    "map-events": "c05b6f11-c9bf-41f1-a815-acb8d4e73ed5",
}
ROOT = "data/storage/derived"


def main() -> int:
    for name, version in VERSIONS.items():
        path = f"{ROOT}/{version}/tables.duckdb"
        con = duckdb.connect(path, read_only=True)
        try:
            for table in [r[0] for r in con.execute("show tables").fetchall()]:
                n = con.execute(f'select count(*) from "{table}"').fetchone()[0]
                cols = con.execute(f'describe "{table}"').fetchall()
                print(f"== {name} | version {version} | table {table} | rows {n}")
                for col in cols:
                    print(f"   {col[0]} : {col[1]}")
        finally:
            con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
