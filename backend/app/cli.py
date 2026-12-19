"""Command-line interface.

    python -m app.cli db-upgrade
    python -m app.cli ingest <folder> [--metadata meta.json] [--roles a,b] [--sync] [--create-roles]
    python -m app.cli reprocess [--only GLOB ...] [--dry-run]
    python -m app.cli search "question" [--roles chat_user,hr] [--k 6]
    python -m app.cli worker
    python -m app.cli versions
    python -m app.cli seed-rbac
    python -m app.cli create-user <username> --roles super_admin [--display-name N]
    python -m app.cli api [--host 0.0.0.0] [--port 8000]
    python -m app.cli repair-review-ok [--dry-run | --apply --backup F | --restore F | --verify]

``create-user`` reads the initial password from ``RAG_NEW_USER_PASSWORD`` or prompts for
it (never from the command line, which would leave it in shell history). The user must
change it at first login.

Ingestion is incremental: each stage stores a fingerprint of its output (file hash +
stage code version, see ``app/ingestion/fingerprint.py``). Re-running ``ingest`` on known
files, or ``reprocess``, re-runs only the stages whose code, settings or input changed.

``--metadata`` (JSON) maps files to document identity, title, visibility and order::

    {"files": [{"path": "hr/policy_v1.docx", "document_key": "hr_policy",
                "title": "...", "roles": ["chat_user"], "order": 1}, ...]}

Files with the same ``document_key`` become versions of one document, processed in
``order``. Without metadata the document key is the relative path, the title is the file
name and visibility is ``DEFAULT_DOCUMENT_ROLES``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from datetime import UTC, datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.bootstrap import bootstrap
from app.core.settings import Settings
from app.db.models import Document, DocumentVersion, IngestRun
from app.db.session import session_scope
from app.services.documents import RegisterOutcome, register_file
from app.services.storage import LocalStorage

logger = logging.getLogger("app.cli")
SKIP_NAMES = {".DS_Store", "Thumbs.db"}


def _plan(folder: Path, metadata: Path | None, default_roles: list[str]) -> list[dict[str, Any]]:
    if metadata is not None:
        items = json.loads(metadata.read_text("utf-8"))["files"]
        return sorted(items, key=lambda x: (x.get("order", 1), x["path"]))
    return [
        {
            "path": p.relative_to(folder).as_posix(),
            "document_key": p.relative_to(folder).as_posix(),
            "title": p.name,
            "roles": default_roles,
            "order": 1,
        }
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name not in SKIP_NAMES and not p.name.startswith(".")
    ]


def cmd_ingest(args: argparse.Namespace, settings: Settings) -> int:
    """Register every file in a folder, then process (inline with --sync, else enqueue)."""
    folder: Path = args.folder.resolve()
    roles = args.roles.split(",") if args.roles else settings.default_document_roles
    plan = _plan(folder, args.metadata, roles)
    if args.only:
        plan = [i for i in plan if any(fnmatch(i["path"], pat) for pat in args.only)]
    storage = LocalStorage(settings.storage_root)
    counts: Counter[str] = Counter()
    with session_scope(settings) as s:
        run = IngestRun(source=str(folder), stats={})
        s.add(run)
        s.flush()
        run_id = run.id
    pipeline = None
    if args.sync:
        from app.ingestion.factory import build_pipeline

        pipeline = build_pipeline(settings)
    for item in plan:
        with session_scope(settings) as s:
            res = register_file(
                s,
                storage,
                folder / item["path"],
                document_key=item["document_key"],
                title=item.get("title") or Path(item["path"]).name,
                role_names=item.get("roles") or roles,
                create_roles=args.create_roles,
            )
        counts[res.outcome.value] += 1
        if res.outcome is RegisterOutcome.DUPLICATE and pipeline is None:
            print(f"duplicate  {item['path']} (same content as version {res.version_id})")
            continue
        if pipeline is not None:  # known files: only stale stages re-run (incremental)
            status = pipeline.run(res.version_id, run_id)
            counts[f"status:{status.value}"] += 1
            print(f"{status.value:12} {item['path']}")
        else:
            from app.workers.jobs import enqueue_version

            enqueue_version(res.version_id, run_id, settings)
            print(f"enqueued     {item['path']}")
    with session_scope(settings) as s:
        finished = s.get(IngestRun, run_id)
        assert finished is not None
        finished.finished_at = datetime.now(UTC)
        finished.stats = {**(finished.stats or {}), "registration": dict(counts)}
    with session_scope(settings) as s:
        run_row = s.get(IngestRun, run_id)
        totals = (run_row.stats or {}).get("totals", {}) if run_row else {}
    print(
        json.dumps({"registration": dict(counts), "totals": totals}, indent=1, ensure_ascii=False)
    )
    llm = {k: v for k, v in totals.items() if k.startswith("llm_")}
    print(f"LLM usage this run: {llm or 'none'}")
    return 0


def cmd_reprocess(args: argparse.Namespace, settings: Settings) -> int:
    """Re-run only the stages whose code, settings or input changed (all stored versions)."""
    from app.db.models import IngestJob
    from app.ingestion.factory import build_pipeline
    from app.ingestion.fingerprint import STAGE_ORDER, stage_fingerprints
    from app.ingestion.pipeline import first_pending_stage

    names = list(STAGE_ORDER)
    todo: list[tuple[Any, str, str]] = []
    with session_scope(settings) as s:
        for v in s.scalars(select(DocumentVersion).order_by(DocumentVersion.file_name)):
            if args.only and not any(fnmatch(v.file_name, pat) for pat in args.only):
                continue
            job = s.scalar(select(IngestJob).where(IngestJob.version_id == v.id))
            i = first_pending_stage(names, job, stage_fingerprints(names, v.sha256, settings))
            if i is not None:
                todo.append((v.id, v.file_name, names[i]))
    counts: Counter[str] = Counter(stage for _, _, stage in todo)
    print(f"{len(todo)} version(s) to re-process; first stale stage: {dict(counts)}")
    for _, name, stage in todo:
        print(f"  from {stage:9} {name}")
    if args.dry_run or not todo:
        return 0
    with session_scope(settings) as s:
        run = IngestRun(source="reprocess", stats={})
        s.add(run)
        s.flush()
        run_id = run.id
    pipeline = build_pipeline(settings)
    for vid, name, _stage in todo:
        status = pipeline.run(vid, run_id)
        print(f"{status.value:12} {name}")
    with session_scope(settings) as s:
        row = s.get(IngestRun, run_id)
        totals = (row.stats or {}).get("totals", {}) if row else {}
        if row:
            row.finished_at = datetime.now(UTC)
    print(json.dumps(totals, indent=1, ensure_ascii=False))
    return 0


def cmd_search(args: argparse.Namespace, settings: Settings) -> int:
    """Retrieve for one question as a user with the given roles (Phase 3 CLI)."""
    from app.retrieval.build import build_retriever, role_ids_for

    roles = role_ids_for(settings, args.roles.split(","))
    r = build_retriever(settings, translate=not args.no_translate)
    res = r.search(args.question, roles, top_k=args.k)
    print(f"language={res.language} translation={res.translation!r} not_found={res.not_found}")
    for n in res.notes:
        print(f"note: {n}")
    for i, h in enumerate(res.hits, 1):
        loc = (
            f"p.{h.page}"
            if h.page
            else f"slide {h.slide}"
            if h.slide
            else f"sheet {h.sheet}"
            if h.sheet
            else (h.heading_path or "")
        )
        print(f"[{i}] {h.rerank_score or 0:.3f}  {h.file_name}  {loc}")
        print("    " + h.text[:200].replace("\n", " "))
    print("timings_ms: " + json.dumps({k: round(v, 1) for k, v in res.timings_ms.items()}))
    return 0


def cmd_investigate(args: argparse.Namespace, settings: Settings) -> int:
    """Bounded multi-tool investigation through the existing app services."""
    from sqlalchemy.orm import sessionmaker

    from app.db.session import get_engine
    from app.planning.planner import ToolContext, investigate
    from app.retrieval.build import build_retriever, role_ids_for

    roles = role_ids_for(settings, args.roles.split(","))
    ctx = ToolContext(
        session=sessionmaker(bind=get_engine(settings))(),
        storage=LocalStorage(settings.storage_root),
        roles=roles,
        settings=settings,
        retriever=build_retriever(settings),
    )
    out = investigate(args.question, ctx)
    print(out.text())
    print("trace: " + json.dumps(out.trace.as_dict(), ensure_ascii=False))
    return 0


def cmd_ask(args: argparse.Namespace, settings: Settings) -> int:
    """Answer one question through the full query pipeline (Phase 4 CLI)."""
    from sqlalchemy.orm import sessionmaker

    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever, role_ids_for

    roles = role_ids_for(settings, args.roles.split(","))
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    pipe = QueryPipeline(
        settings, build_retriever(settings), factory, LocalStorage(settings.storage_root)
    )
    a = pipe.answer(args.question, roles)
    print(
        f"model={pipe.model_label} route={a.route} language={a.language} "
        f"not_found={a.not_found} language_fix={a.language_fix}"
    )
    print(a.text)
    for s in a.sources:
        mark = "*" if s.n in a.cited else " "
        print(f" {mark}[{s.n}] {s.label()}")
    if a.sql:
        print(f"sql: {a.sql}")
    print("timings_ms: " + json.dumps({k: round(v) for k, v in a.timings_ms.items()}))
    return 0


def cmd_versions(args: argparse.Namespace, settings: Settings) -> int:
    """List document versions and statuses."""
    with session_scope(settings) as s:
        rows = s.execute(
            select(
                Document.document_key,
                DocumentVersion.version_no,
                DocumentVersion.status,
                DocumentVersion.is_latest,
                DocumentVersion.status_reason,
            )
            .join(DocumentVersion)
            .order_by(Document.document_key, DocumentVersion.version_no)
        )
        for key, no, status, latest, reason in rows:
            print(f"{status.value:12} v{no}{'*' if latest else ' '} {key}  {reason or ''}")
    return 0


def cmd_db_upgrade(args: argparse.Namespace, settings: Settings) -> int:
    """Apply Alembic migrations."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).parent / "db" / "migrations"))
    command.upgrade(cfg, "head")
    return 0


def cmd_worker(args: argparse.Namespace, settings: Settings) -> int:
    """Run an RQ worker on the ingest queue."""
    from rq import Worker

    from app.workers.jobs import ingest_queue

    queue = ingest_queue(settings)
    Worker([queue], connection=queue.connection).work(with_scheduler=False)
    return 0


def cmd_render(args: argparse.Namespace, settings: Settings) -> int:
    """Run only the render stage (Office page images + chunk mapping) on stored versions.

    For versions ingested before the stage existed; new uploads get it in the pipeline.
    The version status is not changed.
    """
    from collections import Counter as _Counter

    from sqlalchemy.orm import sessionmaker

    from app.db.session import get_engine
    from app.ingestion.pipeline import StageContext
    from app.ingestion.stages.render import RENDERED, RenderStage

    stage = RenderStage()
    storage = LocalStorage(settings.storage_root)
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    totals: _Counter[str] = _Counter()
    with factory() as s:
        ids = [
            v.id
            for v in s.scalars(select(DocumentVersion).order_by(DocumentVersion.file_name))
            if v.file_type.lower() in RENDERED
            and (not args.only or any(fnmatch(v.file_name, pat) for pat in args.only))
        ]
    for vid in ids:
        with factory() as s:
            v = s.get(DocumentVersion, vid)
            assert v is not None
            ctx = StageContext(s, settings, storage, v)
            stage.reset(ctx)
            stage.run(ctx)
            s.commit()
            r = (v.file_metadata or {}).get("render", {})
            totals.update(ctx.stats)
            print(
                f"{r.get('status', '-'):7} pages={r.get('pages', 0):3} "
                f"mapped={r.get('mapped', 0)}/{r.get('chunks', 0)}  {v.file_name}"
            )
    print(json.dumps(dict(totals)))
    return 0


def cmd_reembed_all(args: argparse.Namespace, settings: Settings) -> int:
    """Re-embed every indexed version into a NEW collection, then switch the alias.

    Uses the stored chunk text (never re-parses files) and the embedding model configured
    now (``EMBEDDING_*``). Searches keep using the old collection until the switch, which
    is one atomic alias operation. Pause ingestion workers while it runs; afterwards set
    ``QDRANT_COLLECTION`` to the new name and restart api/worker (``make doctor`` checks).
    """
    from sqlalchemy.orm import sessionmaker

    from app.db.models import VersionStatus
    from app.db.session import get_engine
    from app.ingestion.factory import _embedder
    from app.ingestion.stages.indexing import version_points
    from app.retrieval.index import QdrantIndex, make_client

    target = args.collection
    client = make_client(settings)
    if target in {c.name for c in client.get_collections().collections}:
        print(f"collection {target!r} exists; choose a new name", file=sys.stderr)
        return 2
    embedder = _embedder(settings)
    index = QdrantIndex(client, settings.qdrant.collection_alias, target, embedder.dim)
    aliases = {a.alias_name: a.collection_name for a in client.get_aliases().aliases}
    old = aliases.get(settings.qdrant.collection_alias)
    # create the collection without touching the live alias
    index.alias = f"{target}__building"
    index.ensure()
    index.alias = settings.qdrant.collection_alias
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    with factory() as s:
        ids = [
            v.id
            for v in s.scalars(
                select(DocumentVersion).where(
                    DocumentVersion.is_latest.is_(True),
                    DocumentVersion.status.in_([VersionStatus.READY, VersionStatus.NEEDS_REVIEW]),
                )
            )
        ]
    total = 0
    for n, vid in enumerate(ids, 1):
        with factory() as s:
            v = s.get(DocumentVersion, vid)
            assert v is not None
            points = version_points(s, settings, v, embedder)
        index.upsert(points)
        total += len(points)
        print(f"[{n}/{len(ids)}] {len(points):5} points  {v.file_name}", flush=True)
    if args.dry_run:
        print(f"built {target} ({total} points); alias NOT switched (--dry-run)")
        return 0
    if index.count() != total:
        print(
            f"point count mismatch ({index.count()} != {total}); alias NOT switched",
            file=sys.stderr,
        )
        return 1
    from qdrant_client import models as qm

    client.update_collection_aliases(
        change_aliases_operations=[
            qm.DeleteAliasOperation(delete_alias=qm.DeleteAlias(alias_name=f"{target}__building"))
        ]
    )
    index.switch_alias()
    print(f"alias {settings.qdrant.collection_alias!r}: {old} -> {target} ({total} points)")
    print(
        f"now set QDRANT_COLLECTION={target} in .env and restart api and worker; "
        f"delete {old} once answers are checked"
    )
    return 0


def cmd_doctor(args: argparse.Namespace, settings: Settings) -> int:
    """Health check of this installation (read-only)."""
    from app.doctor import report, run

    return report(run(settings, deep=args.deep))


def cmd_qdrant_snapshot(args: argparse.Namespace, settings: Settings) -> int:
    """Snapshot every collection (files appear in Qdrant's snapshots folder) + aliases.

    Writes ``qdrant_backup.json`` ({collection: snapshot file name, aliases}) to ``out``.
    """
    from app.retrieval.index import make_client

    c = make_client(settings)
    out: dict[str, Any] = {"collections": {}, "aliases": {}}
    for col in c.get_collections().collections:
        snap = c.create_snapshot(col.name, wait=True)
        assert snap is not None
        out["collections"][col.name] = snap.name
        print(f"snapshot {col.name}: {snap.name}")
    out["aliases"] = {a.alias_name: a.collection_name for a in c.get_aliases().aliases}
    Path(args.out).mkdir(parents=True, exist_ok=True)
    (Path(args.out) / "qdrant_backup.json").write_text(json.dumps(out, indent=1), "utf-8")
    return 0


def cmd_qdrant_restore(args: argparse.Namespace, settings: Settings) -> int:
    """Recover collections from snapshots in Qdrant's snapshots folder, then the aliases."""
    from qdrant_client import models as qm

    from app.retrieval.index import make_client

    meta = json.loads((Path(args.backup) / "qdrant_backup.json").read_text("utf-8"))
    c = make_client(settings)
    for col, snap in meta["collections"].items():
        c.recover_snapshot(
            col, location=f"file://{args.snapshots_dir.rstrip('/')}/{col}/{snap}", wait=True
        )
        print(f"restored {col} ({c.count(col, exact=True).count} points)")
    ops: list[Any] = [
        qm.CreateAliasOperation(create_alias=qm.CreateAlias(collection_name=col, alias_name=a))
        for a, col in meta["aliases"].items()
    ]
    existing = {a.alias_name for a in c.get_aliases().aliases}
    ops = [
        qm.DeleteAliasOperation(delete_alias=qm.DeleteAlias(alias_name=a))
        for a in meta["aliases"]
        if a in existing
    ] + ops
    if ops:
        c.update_collection_aliases(change_aliases_operations=ops)
    print(f"aliases: {meta['aliases']}")
    return 0


def cmd_purge_trash(args: argparse.Namespace, settings: Settings) -> int:
    """Permanently delete documents whose trash retention has passed (also hourly in the API)."""
    from app.ingestion.factory import build_index
    from app.services.audit import audit
    from app.services.document_admin import purge_expired

    with session_scope(settings) as s:
        done = purge_expired(
            s,
            LocalStorage(settings.storage_root),
            build_index(settings),
            settings.trash_retention_days,
        )
        for doc_id, title in done:
            audit(
                s,
                "document_purged",
                username="cli",
                target_type="document",
                target_id=doc_id,
                details={"title": title},
            )
    print(f"purged {len(done)} document(s)")
    return 0


def cmd_seed_rbac(args: argparse.Namespace, settings: Settings) -> int:
    """Create the permission catalogue and seeded roles (idempotent)."""
    from app.services.rbac import seed_rbac

    with session_scope(settings) as s:
        seed_rbac(s)
    print("permissions and seeded roles are present")
    return 0


def cmd_create_user(args: argparse.Namespace, settings: Settings) -> int:
    """Create a user (first super admin, or scripted provisioning)."""
    import getpass
    import os

    from app.core.security import hash_password, password_problems
    from app.db.models import Role, User
    from app.services.audit import audit
    from app.services.rbac import seed_rbac

    password = os.environ.get("RAG_NEW_USER_PASSWORD") or getpass.getpass("Initial password: ")
    problems = password_problems(password, settings, args.username)
    if problems:
        print(f"password rejected: {problems}", file=sys.stderr)
        return 2
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    with session_scope(settings) as s:
        seed_rbac(s)
        if s.scalar(select(User).where(User.username == args.username)):
            print(f"user {args.username!r} exists", file=sys.stderr)
            return 1
        found = list(s.scalars(select(Role).where(Role.name.in_(roles))))
        if {r.name for r in found} != set(roles):
            print(f"unknown roles: {sorted(set(roles) - {r.name for r in found})}", file=sys.stderr)
            return 2
        user = User(
            username=args.username,
            display_name=args.display_name or args.username,
            password_hash=hash_password(password),
            must_change_password=True,
            roles=found,
        )
        s.add(user)
        s.flush()
        audit(
            s,
            "user_created",
            username="cli",
            target_type="user",
            target_id=user.id,
            details={"username": user.username, "roles": roles},
        )
    print(f"created {args.username} with roles {roles}")
    return 0


def cmd_api(args: argparse.Namespace, settings: Settings) -> int:
    """Serve the API with uvicorn."""
    import uvicorn

    # log_config=None: uvicorn keeps our logging (JSON + privacy filter, app.core.logging)
    uvicorn.run("app.api.main:app", host=args.host, port=args.port, workers=1, log_config=None)
    return 0


def cmd_ingest_ssb(args: argparse.Namespace, settings: Settings) -> int:
    """Ingest the SSB sample (pilot by default) through the existing pipeline."""
    from app.ssb import ingest as ssb_ingest
    from app.ssb.sample import sample_root

    if args.full and not args.authorized_full:
        print(
            "full SSB ingestion is gated: pass --authorized-full after the GO FULL instruction",
            file=sys.stderr,
        )
        return 2
    root = sample_root(args.root or None)
    if args.refresh_metadata:
        out = ssb_ingest.refresh_metadata(settings, root, dry_run=args.dry_run)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    plan = ssb_ingest.build_plan(
        root, pilot=not args.full, narrative_limit=args.limit, table_limit=args.table_limit
    )
    ssb_ingest.write_plan(plan, Path(args.plan))
    print(json.dumps(plan.summary(), ensure_ascii=False, indent=1)[:6000])
    if args.dry_run:
        return 0
    out = ssb_ingest.ingest_plan(settings, plan, limit=args.max_items)
    print(json.dumps(out, ensure_ascii=False, indent=1)[:6000])
    return 0


def cmd_repair_review_ok(args: argparse.Namespace, settings: Settings) -> int:
    """Report, apply, verify or restore the ``review_ok`` payload repair.

    Dry-run is the default and is read-only. ``--apply`` writes only the
    ``review_ok`` payload of the stale points, after saving their previous
    values to ``--backup``; ``--restore`` puts them back from that file.
    """
    from sqlalchemy.orm import sessionmaker

    from app.db.session import get_engine
    from app.ingestion.factory import build_index
    from app.services.review_repair import (
        apply_repair,
        build_manifest,
        index_review_state,
        restore_repair,
        version_review_states,
    )

    index = build_index(settings)
    client = index.client
    collection = args.collection or index.collection
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    with factory() as session:
        states = version_review_states(session)
    if args.restore:
        out: dict[str, Any] = restore_repair(client, collection, Path(args.restore))
    elif args.apply:
        if not args.backup:
            print("--apply requires --backup PATH (restore file)", file=sys.stderr)
            return 2
        out = apply_repair(client, collection, states, Path(args.backup))
    elif args.verify:
        rows = index_review_state(client, collection, states)
        wrong = [r for r in rows if r.needs_repair]
        out = {
            "mode": "verify",
            "collection": collection,
            "versions_needing_repair": len(wrong),
            "points_needing_repair": sum(r.wrong_points for r in wrong),
        }
    else:
        out = build_manifest(client, collection, states)
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(text, encoding="utf-8")
    summary = out.get("summary", out)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if args.json:
        print(f"full manifest written to {args.json}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest", help="register and process every file in a folder")
    p.add_argument("folder", type=Path)
    p.add_argument("--metadata", type=Path)
    p.add_argument("--roles", help="comma-separated visibility roles (default from settings)")
    p.add_argument("--sync", action="store_true", help="process inline instead of enqueueing")
    p.add_argument("--create-roles", action="store_true", help="create unknown roles")
    p.add_argument("--only", nargs="*", help="only these relative paths (glob patterns)")
    r = sub.add_parser("reprocess", help="re-run stale stages of stored versions (incremental)")
    r.add_argument("--only", nargs="*", help="only these file names (glob patterns)")
    r.add_argument("--dry-run", action="store_true", help="show the plan, run nothing")
    q = sub.add_parser("search", help="retrieve for a question as a user (roles)")
    q.add_argument("question")
    q.add_argument("--roles", default="chat_user", help="comma-separated role names")
    q.add_argument("--k", type=int, default=None)
    q.add_argument("--no-translate", action="store_true")
    a = sub.add_parser("ask", help="answer a question through the query pipeline")
    a.add_argument("question")
    a.add_argument("--roles", default="chat_user", help="comma-separated role names")
    i = sub.add_parser("investigate", help="bounded multi-tool investigation")
    i.add_argument("question")
    i.add_argument("--roles", default="chat_user", help="comma-separated role names")
    sub.add_parser("versions", help="list document versions")
    sub.add_parser("db-upgrade", help="apply database migrations")
    sub.add_parser("worker", help="run an ingestion worker")
    sub.add_parser("seed-rbac", help="create permissions and seeded roles")
    dr = sub.add_parser("doctor", help="check configuration, services, models and network")
    dr.add_argument("--deep", action="store_true", help="also hash model files (slow)")
    qs = sub.add_parser("qdrant-snapshot", help="snapshot all collections (backup)")
    qs.add_argument("out", help="folder for qdrant_backup.json")
    qr = sub.add_parser("qdrant-restore", help="recover collections from snapshots (restore)")
    qr.add_argument("backup", help="folder with qdrant_backup.json")
    qr.add_argument(
        "--snapshots-dir",
        default="/qdrant/snapshots",
        help="snapshots folder as seen by the Qdrant server",
    )
    sub.add_parser("purge-trash", help="delete documents whose trash retention has passed")
    re_ = sub.add_parser(
        "reembed-all", help="re-embed all chunks into a new collection, switch alias"
    )
    re_.add_argument("collection", help="new physical collection name, e.g. chunks_bge-m3_v2")
    re_.add_argument("--dry-run", action="store_true", help="build it but do not switch the alias")
    rr = sub.add_parser("render", help="render Office page images and map chunks (only)")
    rr.add_argument("--only", nargs="*", help="only these file names (glob patterns)")
    u = sub.add_parser("create-user", help="create a user (password from env or prompt)")
    u.add_argument("username")
    u.add_argument("--roles", required=True, help="comma-separated role names")
    u.add_argument("--display-name", default="")
    w = sub.add_parser("api", help="serve the HTTP API")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8000)
    rv = sub.add_parser(
        "repair-review-ok", help="repair stale review_ok payloads (default: dry run)"
    )
    mode = rv.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="write the authoritative values")
    mode.add_argument("--restore", metavar="BACKUP", help="undo a repair from its backup file")
    mode.add_argument("--verify", action="store_true", help="only count what still disagrees")
    rv.add_argument("--dry-run", action="store_true", help="report only (the default)")
    rv.add_argument("--backup", type=Path, help="where to write the restore file (with --apply)")
    rv.add_argument("--json", type=Path, help="also write the full manifest/report here")
    rv.add_argument("--collection", default="", help="physical collection (default: configured)")
    ss = sub.add_parser("ingest-ssb", help="ingest the SSB sample (pilot by default)")
    ss.add_argument("--root", default="", help="SSB sample directory (default: the known one)")
    ss.add_argument("--full", action="store_true", help="full sample (needs --authorized-full)")
    ss.add_argument(
        "--authorized-full",
        action="store_true",
        help="confirm the GO FULL instruction was given",
    )
    ss.add_argument("--limit", type=int, default=1000, help="pilot narrative records")
    ss.add_argument("--table-limit", type=int, default=8, help="pilot structured tables")
    ss.add_argument("--max-items", type=int, default=None, help="stop after N items (resume)")
    ss.add_argument("--dry-run", action="store_true", help="write the plan, ingest nothing")
    ss.add_argument(
        "--refresh-metadata",
        action="store_true",
        help="only re-apply SSB provenance to already-ingested SSB versions",
    )
    ss.add_argument("--plan", default="data/ssb/ingest_plan.json", help="plan output file")
    args = ap.parse_args(argv)
    settings = bootstrap()
    handlers = {
        "ingest": cmd_ingest,
        "reprocess": cmd_reprocess,
        "search": cmd_search,
        "ask": cmd_ask,
        "investigate": cmd_investigate,
        "versions": cmd_versions,
        "db-upgrade": cmd_db_upgrade,
        "worker": cmd_worker,
        "seed-rbac": cmd_seed_rbac,
        "purge-trash": cmd_purge_trash,
        "doctor": cmd_doctor,
        "qdrant-snapshot": cmd_qdrant_snapshot,
        "qdrant-restore": cmd_qdrant_restore,
        "reembed-all": cmd_reembed_all,
        "render": cmd_render,
        "create-user": cmd_create_user,
        "api": cmd_api,
        "repair-review-ok": cmd_repair_review_ok,
        "ingest-ssb": cmd_ingest_ssb,
    }
    return handlers[args.cmd](args, settings)


if __name__ == "__main__":
    sys.exit(main())
