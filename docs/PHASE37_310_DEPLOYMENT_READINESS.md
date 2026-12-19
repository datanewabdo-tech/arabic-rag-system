# Phases 3.7-3.10 - deployment readiness

## Verdict: CONDITIONALLY READY

The candidate passes the gates that could be executed, but the independent evaluation (G3) and dedicated security/performance runs (G4) are not complete. It is not ready for a final deployment review until those are done.

| Item | Value |
|---|---|
| Candidate image | `rag-backend:1.0.21-candidate` |
| Candidate digest | `sha256:c414c4a04c6641bbc87482e242794e0a3411434ef56e673f6e1c9eb52af786fd` |
| Source commit | `9b84b34` |
| Current development image | `rag-backend:1.0.19` = `sha256:4007a1d9e6bb…` |
| Database revision | `5d2c9a7b41e0` (no migration) |
| Configuration | `VERIFIER_MODE` (default observe), `CORRECTIVE_RETRIEVAL_MODE` (default shadow) |

## Remaining prerequisites

1. Create and freeze the independent development/validation/sealed sets (60 each, >=25 % Arabic, >=20 cross-lingual cases in validation+sealed), hash them, keep sealed expected answers outside the working tree.
2. Run the historical and independent suites, including Arabic/English/cross-lingual categories, citation correctness and claim support.
3. Measure corrective-retrieval trigger/help/harm and false-trigger rate; keep it shadow unless the gates pass.
4. Validate enforce mode independently; keep observe unless it passes.
5. Dedicated authorization, prompt-injection, concurrency and stage-level performance runs.
6. Run the sealed set exactly once on the final candidate.

## Backup checks (before any future deployment)

Verify `D:\backups\deploy-1.0.19-20261219-170914` (SHA256SUMS, readable dump) or create a fresh backup.

## Migration requirements

None: no schema change.

## Deployment risks

Verifier observe adds deterministic CPU work per answer; corrective shadow doubles retrieval only on empty filtered searches; enforce mode could remove content if enabled without validation.

## Deployment commands (documentation only - DO NOT EXECUTE)

```powershell
cd D:\arabic-rag-system
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.21-candidate' | Set-Content .env -NoNewline
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```

## Rollback commands (documentation only - DO NOT EXECUTE)

```powershell
cd D:\arabic-rag-system
(Get-Content .env -Raw) -replace '(?m)^RAG_BACKEND_IMAGE=.*$', 'RAG_BACKEND_IMAGE=rag-backend:1.0.19' | Set-Content .env -NoNewline
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker
docker compose -p rag-prod -f docker-compose.prod.yml restart frontend
```
