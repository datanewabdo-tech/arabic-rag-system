# SSB integration - rollback

Only records introduced by the SSB integration are removed. Existing IMF and
other documents are never touched. SSB records are identified by
`documents.document_key LIKE 'ssb:%'` (one document per SSB record/report/table),
so the rollback is a source-scoped operation.

Run everything with the deployment's own file:

```bash
DC="docker compose -p rag-prod -f docker-compose.prod.yml"
```

## 1. Inventory (read-only, before anything)

```bash
$DC exec -T postgres psql -U rag -d rag -c \
 "select d.document_key,
         (select count(*) from document_versions v where v.document_id = d.id) as versions,
         d.deleted_at
  from documents d where d.document_key like 'ssb:%' order by 1;"

# SSB points in Qdrant (read-only)
$DC exec -T api python -c "
from qdrant_client import QdrantClient, models
from app.core.settings import Settings
s = Settings(); k = s.qdrant.api_key
c = QdrantClient(url=s.qdrant.url, api_key=k.get_secret_value() if k else None)
print('ssb points:', c.count(s.qdrant.collection_alias, count_filter=models.Filter(must=[
    models.FieldCondition(key='corpus', match=models.MatchValue(value='ssb'))]), exact=True).count)"
```

Record both numbers. They are the expected values after the purge.

## 2. Soft delete (trash) - reversible, hides SSB from answers at once

Uses the application's own service (`trash_document`): it sets `deleted_at` and
empties the Qdrant visibility payload, so no query (retrieval or SQL) can read
the documents. The rows stay restorable for `TRASH_RETENTION_DAYS`.

```bash
$DC exec -T api python - <<'PY'
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from app.core.settings import Settings
from app.db.models import Document
from app.db.session import get_engine
from app.ingestion.factory import build_index
from app.services.document_admin import trash_document

s = Settings()
factory = sessionmaker(bind=get_engine(s), expire_on_commit=False)
index = build_index(s)
with factory() as db:
    docs = list(db.scalars(select(Document).where(
        Document.document_key.like("ssb:%"), Document.deleted_at.is_(None))))
    for d in docs:
        trash_document(db, index, d, None)
    db.commit()
    print("trashed", len(docs))
PY
```

Verify: the inventory query now shows `deleted_at` set for every `ssb:%` row,
and a question about an SSB vessel returns "not found".

To restore instead (undo the rollback):
`app.services.document_admin.restore_document(db, index, doc)` for each trashed
document (or the API's trash restore endpoint).

## 3. Permanent removal (only when the trash retention has passed)

Hard delete goes through `delete_document`: index points first (answers stop at
once), then derived files and originals, then the rows (ON DELETE CASCADE).
This is irreversible - take and verify a backup first.

```bash
$DC exec -T api python - <<'PY'
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from app.core.settings import Settings
from app.db.models import Document
from app.db.session import get_engine
from app.ingestion.factory import build_index
from app.services.document_admin import delete_document
from app.services.storage import LocalStorage

s = Settings()
factory = sessionmaker(bind=get_engine(s), expire_on_commit=False)
index = build_index(s)
storage = LocalStorage(s.storage_root)
with factory() as db:
    docs = list(db.scalars(select(Document).where(Document.document_key.like("ssb:%"))))
    n = sum(delete_document(db, storage, index, d) for d in docs)
    db.commit()
    print("documents", len(docs), "versions", n)
PY
```

## 4. Verification after the rollback

```bash
# no SSB documents left
$DC exec -T postgres psql -U rag -d rag -tA -c \
 "select count(*) from documents where document_key like 'ssb:%';"        # expect 0 after purge

# no SSB points left
# (same count query as step 1)                                              # expect 0

# existing data unchanged: this must equal the pre-integration snapshot
$DC exec -T postgres psql -U rag -d rag -tA -c \
 "select 'documents', count(*) from documents union all
  select 'versions', count(*) from document_versions union all
  select 'chunks', count(*) from chunks;"
```

## 5. What is never done

* No `docker compose down -v`, no volume removal, no collection deletion.
* No deletion of non-SSB rows, points, files or backups.
* No direct SQL `DELETE` on Qdrant/PostgreSQL outside these application
  functions.
