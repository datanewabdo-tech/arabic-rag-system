"""Ingest the SSB sample through the existing ingestion pipeline.

Reuses the production stages (parse -> quality -> tables -> chunk -> embed ->
finalize) with enrichment disabled for SSB records: they are short, and one
enrichment LLM call per chunk would dominate ingestion time without adding
retrieval value. Every record becomes one RAG document whose ``document_key`` is
the stable SSB id, so re-running is idempotent (SHA-256 duplicate detection) and
a changed record becomes a new version of the same document.
"""

from __future__ import annotations

import json
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.ingestion.factory import build_pipeline
from app.services.documents import RegisterOutcome, register_file
from app.services.storage import LocalStorage
from app.ssb import sample
from app.ssb.sample import SsbRecord


def _narrative(rec: SsbRecord) -> bool:
    if rec.collection in sample.OPERATIONAL_COLLECTIONS:
        return False
    if rec.collection in sample.NARRATIVE_COLLECTIONS:
        return True
    return rec.kind in sample.NARRATIVE_KINDS


def stratified(records: list[SsbRecord], limit: int) -> list[SsbRecord]:
    """Proportional sample over (collection, kind), evenly spaced inside each group."""
    if limit <= 0 or len(records) <= limit:
        return records
    groups: dict[tuple[str, str], list[SsbRecord]] = {}
    for r in records:
        groups.setdefault((r.collection, r.kind), []).append(r)
    total = len(records)
    picked: list[SsbRecord] = []
    for _, group in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        share = max(1, round(limit * len(group) / total))
        share = min(share, len(group))
        step = len(group) / share
        picked.extend(group[int(i * step)] for i in range(share))
    if len(picked) > limit:
        step = len(picked) / limit
        picked = [picked[int(i * step)] for i in range(limit)]
    return picked


@dataclass
class IngestPlan:
    """What the pilot/full ingestion will process."""

    root: Path
    records: list[SsbRecord] = field(default_factory=list)
    reports: list[Path] = field(default_factory=list)
    docs: list[tuple[str, Path]] = field(default_factory=list)  # (relative name, path)
    tables: list[tuple[str, str, Path]] = field(default_factory=list)  # key, title, path
    skipped: dict[str, str] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        kinds = Counter(f"{r.collection}/{r.kind}" for r in self.records)
        return {
            "root": str(self.root),
            "records": len(self.records),
            "record_kinds": dict(kinds.most_common()),
            "reports": [p.name for p in self.reports],
            "docs": [name for name, _ in self.docs],
            "tables": [t[0] for t in self.tables],
            "skipped": self.skipped,
        }


def build_plan(
    root: Path,
    *,
    pilot: bool,
    narrative_limit: int = 1000,
    table_limit: int = 8,
) -> IngestPlan:
    """Plan the pilot (small, representative) or full ingestion."""
    plan = IngestPlan(root=root)
    all_records = [r for r in sample.iter_documents(root) if _narrative(r)]
    plan.records = stratified(all_records, narrative_limit) if pilot else all_records
    plan.reports = sample.canonical_reports(root)
    plan.docs = [(p.relative_to(root).as_posix(), p) for p in sample.documentation_files(root)]
    for name in sorted(sample.DUPLICATE_REPORTS):
        plan.skipped[name] = "rendered duplicate of a canonical report (see assessment §6)"
    # structured tables, in priority order for the pilot
    tables_dir = Path(tempfile.mkdtemp(prefix="ssb-tables-"))
    fixes = sample.fixes_path(root)
    plan.tables.append(("ssb:table:fixes", "SSB structured data: AIS fixes", fixes))
    structured = [
        ("vessels/tracked-vessels.jsonl", "ssb:table:tracked-vessels", "tracked vessels"),
        ("vessels/events.jsonl", "ssb:table:vessel-events", "vessel events"),
        ("vessels/screening-state.jsonl", "ssb:table:screening-state", "screening state"),
        ("naval/ais-contacts.jsonl", "ssb:table:ais-contacts", "military AIS contacts"),
        ("vessels/area-contacts.jsonl", "ssb:table:area-contacts", "Egypt area contacts"),
        ("maps/map-events.jsonl", "ssb:table:map-events", "map events"),
        ("naval/ship-sightings.jsonl", "ssb:table:ship-sightings", "ship sightings"),
    ]
    for i, (rel, key, label) in enumerate(structured):
        if pilot and i >= table_limit - 1:
            plan.skipped[rel] = "structured table deferred to the full phase"
            continue
        recs = [
            sample.SsbRecord(str(d["id"]), str(d.get("text") or ""), dict(d.get("metadata") or {}))
            for d in (
                json.loads(line)
                for line in (root / rel).read_text(encoding="utf-8").splitlines()
                if line.strip()
            )
        ]
        out = tables_dir / (Path(rel).stem + ".csv")
        sample.records_to_csv(recs, out)
        plan.tables.append((key, f"SSB structured data: {label}", out))
    return plan


def _register_and_run(
    session: Session,
    pipeline: Any,
    storage: LocalStorage,
    path: Path,
    *,
    document_key: str,
    title: str,
    role_names: list[str],
    file_metadata: dict[str, Any],
) -> tuple[str, str]:
    """Register one file and process it; returns (outcome, final status)."""
    result = register_file(
        session,
        storage,
        path,
        document_key=document_key,
        title=title,
        role_names=role_names,
        file_metadata=file_metadata,
    )
    session.commit()
    if result.outcome is RegisterOutcome.DUPLICATE:
        return "duplicate", "duplicate"
    status = pipeline.run(result.version_id)
    return str(result.outcome), str(getattr(status, "value", status))


def ingest_plan(
    settings: Settings,
    plan: IngestPlan,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    progress: Any = print,
) -> dict[str, Any]:
    """Run the plan through the real pipeline; additive, idempotent and resumable."""
    role_names = list(settings.default_document_roles)
    storage = LocalStorage(settings.storage_root)
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    pipeline = build_pipeline(settings, include_enrich=False)
    counts: Counter[str] = Counter()
    failures: list[dict[str, str]] = []
    work = Path(tempfile.mkdtemp(prefix="ssb-ingest-"))
    items = (
        [("record", r) for r in plan.records]
        + [("report", p) for p in plan.reports]
        + [("doc", d) for d in plan.docs]
        + [("table", t) for t in plan.tables]
    )
    if limit is not None:
        items = items[:limit]
    progress(f"plan: {len(items)} items, roles={role_names}, dry_run={dry_run}")
    for i, (kind, item) in enumerate(items, 1):
        if kind == "record":
            rec: SsbRecord = item
            path = work / rec.file_name()
            path.write_text(rec.markdown(), encoding="utf-8")
            key, title, meta = rec.document_key, rec.title(), rec.file_metadata()
        elif kind == "table":
            key, title, src = item
            path, meta = src, {"corpus": "ssb", "ssb": {"id": key, "sample_file": src.name}}
        elif kind == "report":
            path = item
            key, title = f"ssb:report:{path.name}", f"SSB report {path.name}"
            meta = {"corpus": "ssb", "ssb": {"id": key, "sample_file": f"reports/{path.name}"}}
        else:
            rel, path = item
            key, title = f"ssb:doc:{rel}", f"SSB documentation {rel}"
            meta = {"corpus": "ssb", "ssb": {"id": key, "sample_file": rel}}
        if dry_run:
            counts["planned"] += 1
            continue
        try:
            with factory() as session:
                outcome, status = _register_and_run(
                    session,
                    pipeline,
                    storage,
                    path,
                    document_key=key,
                    title=title,
                    role_names=role_names,
                    file_metadata=meta,
                )
            counts[outcome] += 1
            counts[f"status:{status}"] += 1
            if status in ("failed",):
                failures.append({"key": key, "status": status})
            if i % 25 == 0 or i == len(items):
                progress(f"[{i}/{len(items)}] {dict(counts)}")
        except Exception as exc:  # one bad record must not stop the batch
            counts["error"] += 1
            failures.append({"key": key, "status": f"error: {type(exc).__name__}: {exc}"[:300]})
    return {"counts": dict(counts), "failures": failures, "dry_run": dry_run}


def record_metadata_map(root: Path) -> dict[str, dict[str, Any]]:
    """document_key -> provenance for every record in the canonical source."""
    out: dict[str, dict[str, Any]] = {}
    with (root / "documents.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            d = json.loads(line)
            rec = SsbRecord(str(d["id"]), str(d.get("text") or ""), dict(d.get("metadata") or {}))
            out[rec.document_key] = rec.file_metadata()
    return out


def refresh_metadata(settings: Settings, root: Path, *, dry_run: bool = False) -> dict[str, Any]:
    """Re-apply SSB provenance to the versions' ``file_metadata`` (SSB documents only).

    The parse stage used to replace ``file_metadata``; the merge fix stops that for
    new ingestions, and this pass restores the provenance of records ingested
    before it. Only ``corpus`` and ``ssb`` are written, only on ``ssb:*`` documents.
    """
    from app.db.models import Document, DocumentVersion

    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    known = record_metadata_map(root)
    changed = same = missing = 0
    with factory() as s:
        rows = s.execute(
            select(DocumentVersion, Document)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Document.document_key.like("ssb:%"))
        ).all()
        for version, document in rows:
            want = known.get(document.document_key)
            if want is None and document.document_key.split(":")[1] in {
                "report",
                "doc",
                "table",
            }:
                rel = document.document_key.split(":", 2)[2]
                want = {"corpus": "ssb", "ssb": {"id": document.document_key, "sample_file": rel}}
            if want is None:
                missing += 1
                continue
            current = version.file_metadata or {}
            if current.get("corpus") == want["corpus"] and current.get("ssb") == want["ssb"]:
                same += 1
                continue
            if not dry_run:
                version.file_metadata = {**current, **want}
            changed += 1
        if not dry_run:
            s.commit()
    return {
        "changed": changed,
        "already_correct": same,
        "not_in_sample": missing,
        "dry_run": dry_run,
    }


def write_plan(plan: IngestPlan, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan.summary(), ensure_ascii=False, indent=1), encoding="utf-8")
