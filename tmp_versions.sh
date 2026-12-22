#!/bin/sh
/app/.venv/bin/python -V
/app/.venv/bin/python - <<'PY'
import duckdb, fastapi, pydantic, qdrant_client, sqlalchemy, torch

print("torch", torch.__version__)
print("fastapi", fastapi.__version__)
print("sqlalchemy", sqlalchemy.__version__)
print("pydantic", pydantic.VERSION)
print("qdrant-client", getattr(qdrant_client, "__version__", "unknown"))
print("duckdb", duckdb.__version__)
PY
