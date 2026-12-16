"""Chunk, enrich and embed stages (CLAUDE.md §5.1 steps 11-12, §5.2)."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update

from app.core.corpus import corpus_of
from app.core.language import detect_language
from app.db.models import Chunk, ChunkKind, Document, Unit, VersionStatus
from app.generation.prompts import load_prompt
from app.ingestion.chunking import chunk_unit
from app.ingestion.enrich import EnrichmentClient
from app.ingestion.pipeline import StageContext
from app.ingestion.status import set_status
from app.retrieval.embeddings import Embedder
from app.retrieval.index import QdrantIndex
from app.retrieval.sparse import document_vector

LOC = {
    "ar": {
        "page": "صفحة",
        "slide": "شريحة",
        "sheet": "ورقة",
        "lines": "الأسطر",
        "doc": "المستند",
        "section": "القسم",
    },
    "en": {
        "page": "page",
        "slide": "slide",
        "sheet": "sheet",
        "lines": "lines",
        "doc": "Document",
        "section": "Section",
    },
}


def _doc_language(units: list[Unit]) -> str:
    return detect_language(" ".join(u.markdown[:400] for u in units)) or "ar"


def context_header(title: str, heading: str | None, c: Chunk, lang: str) -> str:
    """'Document | Section | page n' line embedded with each child chunk."""
    L = LOC.get(lang, LOC["ar"])
    parts = [f"{L['doc']}: {title}"]
    if heading:
        parts.append(f"{L['section']}: {heading}")
    if c.page:
        parts.append(f"{L['page']} {c.page}")
    if c.slide:
        parts.append(f"{L['slide']} {c.slide}")
    if c.sheet:
        parts.append(f"{L['sheet']} {c.sheet}")
    if c.line_start:
        parts.append(f"{L['lines']} {c.line_start}-{c.line_end}")
    return " | ".join(parts)


class ChunkStage:
    """Units -> parent and child chunks (readable units only)."""

    name = "chunk"

    def __init__(self, embedder: Embedder) -> None:
        """Token counting uses the embedding model's tokenizer."""
        self.embedder = embedder

    def reset(self, ctx: StageContext) -> None:
        """Delete this version's chunks."""
        ctx.session.execute(delete(Chunk).where(Chunk.version_id == ctx.version.id))
        ctx.session.flush()

    def run(self, ctx: StageContext) -> None:
        """Chunk every readable unit."""
        v = ctx.version
        set_status(v, VersionStatus.CHUNKING)
        cfg = ctx.settings.chunking
        units = ctx.session.scalars(
            select(Unit).where(Unit.version_id == v.id).order_by(Unit.ordinal)
        ).all()
        title = ctx.session.get(Document, v.document_id).title  # type: ignore[union-attr]
        lang = _doc_language(list(units))
        langs: Counter[str] = Counter()
        ordinal = 0
        for u in units:
            if u.needs_review:
                continue
            drafts = chunk_unit(
                {"blocks": u.blocks, "heading_path": u.heading_path},
                self.embedder.count_tokens,
                target=cfg.target_tokens,
                overlap=cfg.overlap_sentences,
                parent_tokens=cfg.parent_tokens,
            )
            parents: list[Chunk] = []
            for d in drafts:
                ordinal += 1
                c = Chunk(
                    id=uuid.uuid4(),
                    version_id=v.id,
                    unit_id=u.id,
                    kind=ChunkKind(d.kind),
                    ordinal=ordinal,
                    text=d.text,
                    token_count=d.tokens,
                    language=d.language,
                    page=u.page,
                    slide=u.slide,
                    sheet=u.sheet,
                    heading_path=d.heading_path,
                    line_start=d.line_start or u.line_start,
                    line_end=d.line_end or u.line_end,
                    is_table=d.is_table,
                    quality_score=u.quality_score,
                    description_status="pending",
                )
                if d.kind == "parent":
                    parents.append(c)
                else:
                    c.parent_id = parents[d.parent_index or 0].id
                    if d.language:
                        langs[d.language] += 1
                c.context_header = context_header(title, c.heading_path, c, lang)
                ctx.session.add(c)
        v.languages = [code for code, _ in langs.most_common()] or [lang]
        ctx.stats["chunks"] += ordinal
        ctx.session.flush()


class EnrichStage:
    """Document summary/keywords and per-chunk context descriptions via the enrichment LLM."""

    name = "enrich"

    def __init__(self, client: EnrichmentClient) -> None:
        """Share one client (and its circuit breaker) across versions in a worker."""
        self.client = client

    def reset(self, ctx: StageContext) -> None:
        """Clear previous enrichment of this version (cached outputs are reused)."""
        ctx.session.execute(
            update(Chunk)
            .where(Chunk.version_id == ctx.version.id)
            .values(description=None, description_status="pending")
        )
        ctx.version.enrichment = {}
        ctx.session.flush()

    def run(self, ctx: StageContext) -> None:
        """Summaries first (cheap), then one call per child chunk."""
        v = ctx.version
        cfg = ctx.settings.enrich
        chunks = ctx.session.scalars(
            select(Chunk).where(Chunk.version_id == v.id).order_by(Chunk.ordinal)
        ).all()
        parents = {c.id: c for c in chunks if c.kind is ChunkKind.PARENT}
        title = ctx.session.get(Document, v.document_id).title  # type: ignore[union-attr]
        lang = (v.languages or ["ar"])[0]
        language_name = "Arabic" if lang == "ar" else "English"
        enrichment: dict[str, Any] = {"model": self.client.model}

        full_text = "\n\n".join(p.text for p in parents.values())[: cfg.max_document_chars]
        summary_prompt = load_prompt("enrichment", "document_summary", "v1")
        res = self.client.complete(
            ctx.session, summary_prompt, {"title": title, "text": full_text}, ctx.stats
        )
        enrichment["summary_status"] = res.status
        enrichment["prompt_versions"] = {"document_summary": summary_prompt.version}
        if res.text:
            try:
                enrichment.update(
                    {
                        k: v
                        for k, v in json.loads(res.text).items()
                        if k in ("summary", "summary_ar", "keywords", "languages")
                    }
                )
            except (json.JSONDecodeError, AttributeError):
                enrichment["summary_status"] = "failed"
                enrichment["error"] = "summary was not valid JSON"
        elif res.error:
            enrichment["error"] = res.error

        units = ctx.session.scalars(select(Unit).where(Unit.version_id == v.id)).all()
        if len(units) >= cfg.section_summary_min_units:
            section_prompt = load_prompt("enrichment", "section_summary", "v1")
            sections = []
            for u in units:
                if u.needs_review or not u.markdown.strip():
                    continue
                r = self.client.complete(
                    ctx.session,
                    section_prompt,
                    {
                        "title": title,
                        "heading_path": u.heading_path or "",
                        "language": language_name,
                        "text": u.markdown[: cfg.max_parent_chars],
                    },
                    ctx.stats,
                )
                sections.append(
                    {
                        "unit": u.ordinal,
                        "heading_path": u.heading_path,
                        "page": u.page,
                        "summary": r.text,
                        "status": r.status,
                    }
                )
            enrichment["sections"] = sections

        chunk_prompt = load_prompt("enrichment", "chunk_context", "v1")
        enrichment["prompt_versions"]["chunk_context"] = chunk_prompt.version
        statuses: Counter[str] = Counter()
        for c in chunks:
            if c.kind is not ChunkKind.CHILD:
                continue
            parent = parents.get(c.parent_id) if c.parent_id else None
            r = self.client.complete(
                ctx.session,
                chunk_prompt,
                {
                    "language": language_name,
                    "title": title,
                    "heading_path": c.heading_path or "",
                    "parent": (parent.text if parent else "")[: cfg.max_parent_chars],
                    "chunk": c.text,
                },
                ctx.stats,
            )
            c.description = r.text
            c.description_status = r.status
            statuses[r.status] += 1
        enrichment["chunk_descriptions"] = dict(statuses)
        v.enrichment = enrichment
        ctx.session.flush()


class EmbedStage:
    """Dense (bge-m3 on header + description + text) and BM25 sparse (§6-normalised) vectors."""

    name = "embed"

    def __init__(self, embedder: Embedder, index: QdrantIndex) -> None:
        """Embedder and Qdrant index."""
        self.embedder, self.index = embedder, index

    def reset(self, ctx: StageContext) -> None:
        """Remove this version's points."""
        self.index.delete_version(ctx.version.id)

    def run(self, ctx: StageContext) -> None:
        """Embed children and upsert with full payload (is_latest follows the version)."""
        set_status(ctx.version, VersionStatus.EMBEDDING)
        points = version_points(ctx.session, ctx.settings, ctx.version, self.embedder)
        self.index.upsert(points)
        ctx.stats["points"] += len(points)


def version_points(session: Any, settings: Any, v: Any, embedder: Embedder) -> list[dict[str, Any]]:
    """Qdrant points (dense + sparse + payload) for a version's child chunks.

    Shared by the embed stage and ``reembed-all`` (which rebuilds a whole collection from
    stored text without re-parsing). Trashed documents get no roles (D-037).
    """
    doc = session.get(Document, v.document_id)
    assert doc is not None
    role_ids = [] if doc.deleted_at is not None else sorted(r.id for r in doc.roles)
    flagged_units = session.scalar(
        select(func.count())
        .select_from(Unit)
        .where(Unit.version_id == v.id, Unit.needs_review.is_(True))
    )
    children = session.scalars(
        select(Chunk)
        .where(Chunk.version_id == v.id, Chunk.kind == ChunkKind.CHILD)
        .order_by(Chunk.ordinal)
    ).all()
    texts = [
        "\n".join(x for x in (c.context_header, c.description or "", c.text) if x) for c in children
    ]
    vectors = embedder.embed(texts) if texts else []
    now = datetime.now(UTC).isoformat()
    avg_len = settings.qdrant.bm25_avg_len
    points = []
    for c, text, vec in zip(children, texts, vectors, strict=True):
        idx, vals = document_vector(text, avg_len)
        points.append(
            {
                "id": c.id,
                "dense": vec,
                "sparse_indices": idx,
                "sparse_values": vals,
                "payload": {
                    "chunk_id": str(c.id),
                    "document_id": str(doc.id),
                    "version_id": str(v.id),
                    "is_latest": bool(v.is_latest),
                    # Source family for corpus-aware retrieval (absent = main on
                    # points indexed before the field existed).
                    "corpus": corpus_of(doc.document_key),
                    # needs_review documents are not silently treated as reliable:
                    # retrieval excludes them unless an operator opts in.
                    #
                    # This must NOT read the version status: points are built while
                    # the version is still EMBEDDING, so every document would be
                    # stamped review_ok=false and become permanently invisible.
                    # The authoritative review state is the units' needs_review
                    # flag, which the quality stage has already set by now.
                    "review_ok": not flagged_units,
                    "file_name": v.file_name,
                    "file_type": v.file_type,
                    "page": c.page,
                    "slide": c.slide,
                    "sheet": c.sheet,
                    "heading_path": c.heading_path,
                    "language": c.language,
                    "allowed_role_ids": role_ids,
                    "parent_id": str(c.parent_id) if c.parent_id else None,
                    "created_at": now,
                    "quality_score": c.quality_score,
                    "line_start": c.line_start,
                    "line_end": c.line_end,
                    "is_table": c.is_table,
                    "text": c.text,
                    "context_header": c.context_header,
                    "description_status": c.description_status,
                },
            }
        )
    return points


def promote_in_index(index: QdrantIndex):  # type: ignore[no-untyped-def]
    """FinalizeStage hook: flip the new version to latest, delete superseded versions."""

    def hook(ctx: StageContext, demoted: list[object]) -> None:
        index.set_latest(ctx.version.id, True)
        for old in demoted:
            index.delete_version(old)  # type: ignore[arg-type]

    return hook
