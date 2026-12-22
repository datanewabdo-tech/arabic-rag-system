import json

d = json.load(open("tmp_phase28_inspect_u8.json", encoding="utf-8"))
for rec in d["structured_tables"]:
    if not rec["document_key"].startswith("ssb:table:"):
        continue
    print("###", rec["document_key"], "|", rec["file_name"])
    for t in rec.get("duckdb_tables", []):
        print("   ", ", ".join(f"{c['name']}:{c['type']}" for c in t["columns"]))
