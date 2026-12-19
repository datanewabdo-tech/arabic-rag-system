# SSB basic-question fix - deployment plan

Authorization: deploy the verified fixes from `a10ed81` to the existing development
environment, only after preflight and backup.

## 1. Source

| Item | Value |
|---|---|
| Branch | `phase313-concurrency-and-arabic` |
| Fix commit | `a10ed81b32f28e5861953f0adaf1c44bf1cbf3a4` |
| 1.0.18 source (`abf38b0`) is an ancestor | yes (`git merge-base --is-ancestor`) |
| Backend changes since 1.0.18 | `app/generation/pipeline.py` +9, `app/ssb/inventory.py` +46, `tests/test_ssb_inventory.py` +28 |
| `llm_cache` race fix in the combined source | yes, `on_conflict_do_nothing` in `app/ingestion/enrich.py` |

## 2. Gates

| Gate | Check |
|---|---|
| G1 | source commit and ancestry verified |
| G2 | `llm_cache` fix present in the combined source |
| G3 | new candidate built, previous image not overwritten |
| G4 | full unit suite green in the candidate |
| G5 | PostgreSQL + Qdrant + storage + config backup, SHA256SUMS verified, dump readable |
| G6 | rollback image and instructions recorded |
| G7 | deploy only the api/worker (and restart frontend) |
| G8 | post-deployment acceptance tests pass |

## 3. Deployment steps (after G1-G6)

1. `docker tag rag-backend:1.0.19-candidate rag-backend:1.0.19`.
2. Change only `RAG_BACKEND_IMAGE` in `.env`.
3. `docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker` (the
   `migrate` service runs `db-upgrade` no-op + `seed-rbac`).
4. `docker compose -p rag-prod -f docker-compose.prod.yml restart frontend`.
5. Verify health, image IDs, counts, revision, roles.

## 4. Acceptance tests

`Show all available SSB vessels`; `اعرض جميع السفن المتاحة في SSB`;
`ما أساليب الخداع البحري التي يعرضها التقرير؟`; English-to-Arabic document
retrieval; pagination; confirmed vs conflicts; citations; `admin`,
`super_admin`, `chat_user`; API/worker/frontend/LLM health; concurrent requests.

Expected inventory: 808 confirmed, 4 conflicts, 7 names with several identities,
463 name-only, 8 datasets examined.

## 5. Rollback

Keep `rag-backend:1.0.18` (`sha256:3d30932c0811…`). On a critical failure set
`RAG_BACKEND_IMAGE=rag-backend:1.0.18`, `up -d api worker`, restart frontend.
No data step: no migration, no data change.
