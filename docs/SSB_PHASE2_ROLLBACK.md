# SSB Phase 2 - rollback

This phase was development and validation only: no deployment, no full
ingestion, no persistent data change.

## 1. Code rollback

All Phase 2 code lives on `fix/phased-final-readiness` (commits after
`13c414e`). To return to the Phase 1 state:

```bash
cd /mnt/d/arabic-rag-system      # D:\arabic-rag-system
git log --oneline -5             # identify the Phase 2 commit(s)
git revert --no-commit <phase2-commit> && git commit -m "Revert SSB Phase 2 changes"
# or, if nothing else was committed since:
git reset --hard 13c414e        # only on a clean tree, never on shared branches
```

The last Phase 1 commit is `13c414e` ("SSB pilot: final evaluation report and
fixes found during the pilot"). The deployed `rag-backend:1.0.7` image does not
contain any SSB code, so production behaviour is unaffected by this rollback.

## 2. Development-state changes

* The SSB code ran from read-only overlays inside the api container
  (`/tmp/ssb_code*`); removing those directories removes the development state.
* The pilot corpus from Phase 1 remains in the shared knowledge base
  (`document_key LIKE 'ssb:%'`, `corpus=ssb`) and was **not modified** in this
  phase. Its rollback is documented in `docs/SSB_ROLLBACK.md`.
* `.env` was not changed in this phase.

## 3. Production data

Confirmed: no PostgreSQL row, Qdrant point, document, upload, volume or
configuration was modified in Phase 2. The only writes were normal runtime
artefacts of running the pipeline (LLM cache entries from evaluation runs), not
document or index changes.

## 4. Verification after a rollback

```bash
DC="docker compose -p rag-prod -f docker-compose.prod.yml"
$DC exec -T postgres psql -U rag -d rag -tA -c \
 "select count(*) from documents where document_key like 'ssb:%';"   # unchanged (1023)
# and the existing corpus counts are the same as before the phase
$DC exec -T postgres psql -U rag -d rag -tA -c \
 "select count(*) from documents where document_key not like 'ssb:%';"
```
