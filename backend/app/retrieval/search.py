"""Hybrid retrieval (CLAUDE.md §7 steps 3, 5-7).

1. Detect the query language (code, not LLM).
2. Cross-lingual expansion: translate the query into the other language (cached LLM call;
   skipped and marked when the LLM is unavailable). The translation is used for BM25
   keyword search only; bge-m3 dense vectors are cross-lingual already.
3. One Qdrant query: dense + BM25 (original and translated) prefetches, fused with
   Reciprocal Rank Fusion. **The permission filter (allowed_role_ids ∩ user roles) and
   is_latest=true are applied inside the query** (non-negotiable #1), so nothing outside
   the user's documents ever leaves Qdrant.
4. Rerank the candidates with the cross-encoder; drop those below the minimum relevance
   threshold; keep the top k. If none passes, the caller answers "not found" without
   calling the generation LLM.
5. Expand children to their parent sections (de-duplicated, in rank order).

Every stage is timed (``SearchResult.timings_ms``).
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from qdrant_client import QdrantClient, models
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.corpus import MAIN, SSB
from app.core.language import detect_language
from app.core.settings import Settings
from app.db.models import Chunk
from app.retrieval.embeddings import Embedder
from app.retrieval.index import DENSE, SPARSE
from app.retrieval.rerank import Reranker
from app.retrieval.sparse import query_vector
from app.services.rbac import ssb_role_ids

Translator = Callable[[str, str], str | None]  # (query, target language) -> translation


@dataclass
class Hit:
    """One retrieved child chunk."""

    chunk_id: str
    document_id: str
    version_id: str
    file_name: str
    page: int | None
    slide: int | None
    sheet: str | None
    heading_path: str | None
    text: str
    context_header: str
    parent_id: str | None
    allowed_role_ids: list[int]
    fusion_score: float
    rerank_score: float | None = None
    language: str | None = None
    line_start: int | None = None
    line_end: int | None = None

    def passage(self) -> str:
        """Text given to the reranker (header gives the passage its document context)."""
        return f"{self.context_header}\n{self.text}" if self.context_header else self.text


@dataclass
class Section:
    """A parent section (what the generator reads), with the children that selected it."""

    parent_id: str | None
    text: str
    hits: list[Hit]


@dataclass
class SearchResult:
    """Outcome of one search."""

    query: str
    language: str | None
    translation: str | None
    candidates: list[Hit]
    hits: list[Hit]  # reranked, above threshold, top k
    sections: list[Section]
    not_found: bool
    timings_ms: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: What was asked versus what the permitted corpus could provide.
    coverage: Any = None


def point_counts_for_version(
    client: QdrantClient, collection: str, version_id: str
) -> tuple[int, int]:
    """(points, points excluded by review_ok) of one document version.

    Read-only. Used to verify searchability instead of inferring it from the
    registry.
    """
    must = [
        models.FieldCondition(key="version_id", match=models.MatchValue(value=str(version_id)))
    ]
    total = client.count(collection, count_filter=models.Filter(must=must), exact=True).count
    blocked = client.count(
        collection,
        count_filter=models.Filter(
            must=[
                *must,
                models.FieldCondition(key="review_ok", match=models.MatchValue(value=False)),
            ]
        ),
        exact=True,
    ).count
    return int(total), int(blocked)


def permission_filter(
    role_ids: Sequence[int],
    *,
    include_needs_review: bool = False,
    corpus: str | None = None,
) -> models.Filter:
    """Latest versions the user may read (any of their roles is allowed).

    ``needs_review`` documents are excluded by default: their extraction is known
    to be unreliable, so citing them as fact would be worse than saying nothing.

    ``corpus`` restricts the source family (``main`` / ``ssb``). It is a routing
    tag applied inside the same query filter - never a replacement for the role
    filter. Points indexed before the field existed count as ``main``.
    """
    must = [
        models.FieldCondition(key="is_latest", match=models.MatchValue(value=True)),
        models.FieldCondition(key="allowed_role_ids", match=models.MatchAny(any=list(role_ids))),
    ]
    if not include_needs_review:
        # review_ok is absent on points indexed before this field existed: treat
        # absent as allowed so a rollout never hides the whole corpus, while
        # explicitly flagged needs_review documents are excluded.
        must.append(
            # Nested filters are valid in Qdrant; the stubs type must as Condition only.
            models.Filter(  # type: ignore[arg-type]
                should=[
                    models.FieldCondition(key="review_ok", match=models.MatchValue(value=True)),
                    models.IsEmptyCondition(is_empty=models.PayloadField(key="review_ok")),
                ]
            )
        )
    if corpus == MAIN:
        must.append(
            models.Filter(  # type: ignore[arg-type]
                should=[
                    models.FieldCondition(key="corpus", match=models.MatchValue(value=MAIN)),
                    models.IsEmptyCondition(is_empty=models.PayloadField(key="corpus")),
                ]
            )
        )
    elif corpus:
        must.append(models.FieldCondition(key="corpus", match=models.MatchValue(value=corpus)))
    return models.Filter(must=must)


def apply_query_aliases(query: str, aliases: dict[str, str]) -> str:
    """Replace known domain aliases in a query (e.g. قوة القدس -> فيلق القدس).

    Documents often use one name for an entity while users use another; without this
    the reranker scores the right passage below the relevance threshold.
    """
    for alias, canonical in (aliases or {}).items():
        if alias and canonical:
            query = query.replace(alias, canonical)
    return query


class Retriever:
    """Runs the retrieval part of the query pipeline."""

    def __init__(
        self,
        settings: Settings,
        client: QdrantClient,
        embedder: Embedder,
        reranker: Reranker | None,
        session_factory: Callable[[], Session],
        translator: Translator | None = None,
        collection: str | None = None,
    ) -> None:
        """``collection`` overrides the alias (used to compare index variants)."""
        self.settings, self.client, self.embedder = settings, client, embedder
        self.reranker, self.session_factory, self.translator = reranker, session_factory, translator
        self.collection = collection or settings.qdrant.collection_alias

    def search(
        self,
        query: str,
        role_ids: Sequence[int],
        *,
        top_k: int | None = None,
        min_score: float | None = None,
        rerank: bool = True,
        expand: bool = True,
        previous_language: str | None = None,
        corpus: str | None = None,
    ) -> SearchResult:
        """Retrieve for ``query`` as a user holding ``role_ids``.

        ``corpus`` routes to one source family. Without it both families are
        queried and their candidates interleaved, so a large corpus (SSB) can
        never crowd another (main) out of the candidate set, or the reverse.
        """
        cfg = self.settings.retrieval
        top_k = top_k or cfg.rerank_top_k
        min_score = cfg.rerank_min_score if min_score is None else min_score
        query = apply_query_aliases(query, cfg.query_aliases)
        t: dict[str, float] = {}
        notes: list[str] = []
        if not role_ids:  # no roles: nothing is visible (never "no filter")
            return SearchResult(query, None, None, [], [], [], True, t, ["user has no roles"])

        t0 = time.perf_counter()
        lang = detect_language(query, previous_language)  # type: ignore[arg-type]
        translation = None
        if cfg.cross_lingual_expansion and self.translator is not None and lang:
            target = "en" if lang == "ar" else "ar"
            translation = self.translator(query, target)
            if translation is None:
                notes.append("query translation unavailable: keyword search on original only")
        t["translate"] = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        dense = self.embedder.embed([query])[0]
        t["embed"] = (time.perf_counter() - t0) * 1000

        # SSB administrators see every SSB document. The expansion is resolved
        # only for the SSB corpus and only when it is queried; the role filter
        # itself stays in the Qdrant query (never "no filter").
        ssb_roles: list[int] | None = None

        def roles_for(source_corpus: str | None) -> Sequence[int]:
            nonlocal ssb_roles
            if source_corpus != SSB:
                return role_ids
            if ssb_roles is None:
                with self.session_factory() as s:
                    ssb_roles = ssb_role_ids(s, list(role_ids))
            return ssb_roles

        def fetch(source_corpus: str | None) -> list[Hit]:
            """One hybrid RRF query for one corpus (or every corpus)."""
            flt = permission_filter(
                roles_for(source_corpus),
                include_needs_review=cfg.include_needs_review,
                corpus=source_corpus,
            )
            prefetch = [models.Prefetch(query=dense, using=DENSE, limit=cfg.candidates, filter=flt)]
            for q in [query] + ([translation] if translation else []):
                idx, vals = query_vector(q)
                if idx:
                    prefetch.append(
                        models.Prefetch(
                            query=models.SparseVector(indices=idx, values=vals),
                            using=SPARSE,
                            limit=cfg.candidates,
                            filter=flt,
                        )
                    )
            res = self.client.query_points(
                self.collection,
                prefetch=prefetch,
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                query_filter=flt,
                limit=cfg.candidates,
                with_payload=True,
            )
            return [_hit(p) for p in res.points]

        t0 = time.perf_counter()
        if corpus is not None:
            candidates = fetch(corpus)
        else:
            # Fair allocation between source families: alternate their ranked
            # candidates, then rerank the merged list once.
            per_corpus = [fetch(MAIN), fetch(SSB)]
            candidates = []
            seen: set[str] = set()
            for i in range(max((len(c) for c in per_corpus), default=0)):
                for group in per_corpus:
                    if i < len(group) and group[i].chunk_id not in seen:
                        seen.add(group[i].chunk_id)
                        candidates.append(group[i])
            candidates = candidates[: cfg.candidates]
        t["qdrant"] = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        if rerank and self.reranker is not None and candidates:
            scores = self.reranker.score(query, [h.passage() for h in candidates])
            for h, s in zip(candidates, scores, strict=True):
                h.rerank_score = s
            ranked = sorted(candidates, key=lambda h: h.rerank_score or 0.0, reverse=True)
            translated_top: set[str] = set()
            if translation and (ranked[0].rerank_score or 0.0) < min_score:
                # Cross-lingual rescue: the reranker scores question/source pairs in two
                # languages low (Phase 3: right chunk at rank 1 with 0.02-0.06). Only when
                # the query would otherwise be "not found", re-score the best candidates
                # against the translated query and keep the higher score.
                head = ranked[: cfg.cross_lingual_rescore]
                again = self.reranker.score(translation, [h.passage() for h in head])
                for h, s2 in zip(head, again, strict=True):
                    h.rerank_score = max(h.rerank_score or 0.0, s2)
                ranked = sorted(candidates, key=lambda h: h.rerank_score or 0.0, reverse=True)
                translated_top = {
                    h.chunk_id
                    for h, _ in sorted(
                        zip(head, again, strict=True), key=lambda p: p[1], reverse=True
                    )[:3]
                }
                notes.append("rescored against the translated query")
            # min_score decides "not found" (is anything relevant at all?); once the best
            # hit passes it, further hits only need keep_score: the second document of a
            # comparison or a conflicting source often scores far below the first.
            best = ranked[0].rerank_score or 0.0 if ranked else 0.0
            cross = (
                bool(translation)
                and bool(ranked)
                and bool(ranked[0].language)
                and ranked[0].language != lang
            )
            if best >= min_score:
                hits = [
                    h
                    for h in ranked
                    if (h.rerank_score or 0.0) >= min(min_score, cfg.rerank_keep_score)
                ][:top_k]
            elif (
                cross
                and best >= cfg.cross_lingual_min_score
                and ranked[0].chunk_id in translated_top
            ):
                # The absolute gate was calibrated on one-language pairs; for a
                # cross-lingual hit it rejects evidence that both the original and the
                # translated query rank first. Accept only with that agreement.
                notes.append("accepted by the cross-lingual gate")
                hits = [
                    h
                    for h in ranked
                    if (h.rerank_score or 0.0) >= min(min_score, cfg.rerank_keep_score)
                ][:top_k]
            else:
                hits = []
        else:
            hits = candidates[:top_k]
        t["rerank"] = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        sections = self._expand(hits) if expand else []
        t["expand"] = (time.perf_counter() - t0) * 1000
        t["total"] = sum(v for k, v in t.items() if k != "total")
        from app.evidence.model import Coverage

        # Authorization-safe: only the corpus families actually searched and
        # generic limitations. Never a count of inaccessible documents, so an
        # ordinary user cannot tell "absent" from "inaccessible".
        coverage = Coverage(
            subject_requested=query,
            subject_matched=", ".join(sorted({h.file_name for h in hits}))[:500],
            datasets_examined=([corpus] if corpus else [MAIN, SSB]),
            records_considered=len(candidates),
            result_limit=top_k,
            truncated=bool(candidates) and len(hits) >= top_k and len(candidates) > len(hits),
            limitations=(
                []
                if hits
                else [
                    "No matching evidence passed the relevance threshold in the permitted documents."
                ]
            )
            + (["Translation was used for keyword search only."] if translation else []),
        )
        return SearchResult(
            query, lang, translation, candidates, hits, sections, not hits, t, notes, coverage
        )

    def _expand(self, hits: list[Hit]) -> list[Section]:
        """Children -> parent sections, de-duplicated, in rank order."""
        parent_ids = [uuid.UUID(h.parent_id) for h in hits if h.parent_id]
        parents: dict[str, str] = {}
        if parent_ids:
            with self.session_factory() as s:
                for c in s.scalars(select(Chunk).where(Chunk.id.in_(parent_ids))):
                    parents[str(c.id)] = c.text
        sections: dict[str, Section] = {}
        for h in hits:
            key = h.parent_id if h.parent_id in parents else f"child:{h.chunk_id}"
            if key not in sections:
                text = parents.get(h.parent_id or "", h.text)
                sections[key] = Section(h.parent_id, text, [])
            sections[key].hits.append(h)
        return list(sections.values())


def _hit(p: Any) -> Hit:
    pl = p.payload or {}
    return Hit(
        chunk_id=str(pl.get("chunk_id", p.id)),
        document_id=pl.get("document_id", ""),
        version_id=pl.get("version_id", ""),
        file_name=pl.get("file_name", ""),
        page=pl.get("page"),
        slide=pl.get("slide"),
        sheet=pl.get("sheet"),
        heading_path=pl.get("heading_path"),
        text=pl.get("text", ""),
        context_header=pl.get("context_header", ""),
        parent_id=pl.get("parent_id"),
        allowed_role_ids=list(pl.get("allowed_role_ids") or []),
        fusion_score=float(p.score or 0.0),
        language=pl.get("language"),
        line_start=pl.get("line_start"),
        line_end=pl.get("line_end"),
    )
