# SSB production deployment - rollback

Scope: rolling back the RAG backend deployment of `rag-backend:1.0.8`
(commit `95fc25e`) to the previous release `rag-backend:1.0.7`
(`sha256:394d560cd810...`). It never touches persistent data.

## 1. What is preserved

* `rag-backend:1.0.7` image (`394d560cd810`) - never overwritten.
* The previous `.env` (with `RAG_BACKEND_IMAGE=rag-backend:1.0.7`) is inside the
  pre-deployment backup folder `D:\backups\deploy-1.0.8-20261216-212701\env`.
* PostgreSQL, Qdrant, Redis volumes, uploads and models - untouched by the
  deployment (no migration is involved).

## 2. Rollback commands

```powershell
cd D:\arabic-rag-system
# 1. point the backend back at the previous release
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.7' | Set-Content .env -NoNewline
# 2. recreate only api + worker on the old image
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
# 3. nginx caches the upstream container IP: restart it
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```

## 3. Verification after a rollback

```powershell
docker ps --format "{{.Names}}|{{.Image}}|{{.Status}}" | Select-String "rag-prod"
curl.exe -k -s -o NUL -w "%{http_code}" https://localhost/api/health    # 200
docker exec rag-prod-api-1 python -m app.cli ask "How many companies does the National Service Projects Organization (NSPO) own?" --roles chat_user
```

Expected: api/worker on `rag-backend:1.0.7`, all services healthy, the NSPO
answer returns 62 cited to page 100.

## 4. No data step

No database migration was applied for this deployment (the database stays at
`5d2c9a7b41e0`), so a rollback has nothing to downgrade. Do not delete or
restore volumes, collections or backups.

## 5. Rollback triggers

API or worker cannot start, existing RAG answers break, the existing corpus
becomes inaccessible, permissions weaken, data integrity is compromised,
Qdrant collections or points disappear, or the services enter a restart loop.
