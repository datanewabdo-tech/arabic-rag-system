#!/bin/sh
export POSTGRES_HOST=rag-verify-pg
export POSTGRES_PORT=5432
export POSTGRES_PASSWORD=verify-Clone-Pass-2026-x9
export QDRANT_URL=http://qdrant:6333
export STORAGE_ROOT=/data/storage
export DUCKDB_PATH=/data/storage/tables.duckdb
export ALLOW_REMOTE_MODELS=false
export LLM_PROVIDER=local
export LLM_BASE_URL=http://llm:8000/v1
export LLM_MODEL=qwen3-8b-awq
export LOCAL_MODEL_HOSTS=llm
export EMBEDDING_LOCAL_PATH=/models/embedding/bge-m3
export RERANKER_LOCAL_PATH=/models/reranker/bge-reranker-v2-m3
export OCR_LOCAL_PATH=/models/ocr/nuqta-arabic-ocr-0.8b
export VLM_LOCAL_PATH=/models/vlm/qwen3-vl-4b-instruct
export PARSING_DOCLING_ARTIFACTS_PATH=/models/docling
export PYTHONPATH=/work/backend:/app
cd /work
python -m app.cli ask "How many companies does the National Service Projects Organization (NSPO) own?" --roles chat_user
