"""Quality check + fallback chain per unit (CLAUDE.md §5.1 steps 5-6, Phase 2 instructions).

For every unit:
  1. Direct text (parser output), and a *repaired* variant when known PDF text-layer
     defects are found (reversed tanween words, %/، placement, flipped codes).
  2. PDF only, if direct text fails: second extractors (Docling with the other text
     backend; raw pdfium text + repair).
  3. No usable text layer: OCR the rendered page.
  4. Image regions (embedded images, image-only slides, standalone images, PDF pictures,
     empty 'tables' that are really pictures): OCR; if OCR finds few words, the vision
     model adds a description.
  5. Still nothing readable -> ``needs_review`` (never indexed silently).
Every candidate is stored in ``extraction_attempts`` with its score.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Literal

from PIL import Image
from sqlalchemy import delete, select

from app.core.language import detect_language
from app.db.models import ExtractionAttempt, ExtractionPath, Unit, VersionStatus
from app.ingestion.model import Block, ParsedUnit
from app.ingestion.ocr import Describer, OCREngine
from app.ingestion.parsers.pdf import parse_pdf, pdfium_page_texts
from app.ingestion.pipeline import StageContext
from app.ingestion.quality import (
    Quality,
    assess,
    detect_corrupted_arabic,
    repair_arabic,
    repair_payload,
    repair_trustworthy,
)
from app.ingestion.status import set_status

PARSED_KEY = "parsed_blocks"  # unit.quality_flags key holding the untouched parser output
IMAGE_LABEL = {"ar": "[نص من صورة]", "en": "[text from image]"}
VISION_LABEL = {"ar": "[وصف الصورة]", "en": "[image description]"}


def _plain(blocks: list[dict[str, Any]]) -> str:
    parts = []
    for b in blocks:
        if b.get("rows"):
            parts += [" ".join(c for c in r if c) for r in b["rows"]]
        elif b.get("text"):
            parts.append(b["text"])
    return "\n".join(p for p in parts if p.strip())


def _is_empty_table(b: dict[str, Any]) -> bool:
    return b.get("kind") == "table" and not any(c for r in (b.get("rows") or []) for c in r)


class QualityStage:
    """Scores, repairs and falls back per unit; runs OCR/vision where needed."""

    name = "quality"

    def __init__(self, ocr: Callable[[], OCREngine], vision: Callable[[], Describer | None]):
        """Engines are created lazily (factories) so units without images cost nothing."""
        self._ocr_factory, self._vision_factory = ocr, vision
        self._ocr: OCREngine | None = None
        self._vision: Describer | None = None
        self._vision_loaded = False

    # -------------------------------------------------------------- engines
    def ocr(self) -> OCREngine:
        """OCR engine (created on first use)."""
        if self._ocr is None:
            self._ocr = self._ocr_factory()
        return self._ocr

    def vision(self) -> Describer | None:
        """Vision describer or None when disabled."""
        if not self._vision_loaded:
            self._vision = self._vision_factory()
            self._vision_loaded = True
        return self._vision

    # -------------------------------------------------------------- stage API
    def reset(self, ctx: StageContext) -> None:
        """Restore parser output and drop previous non-direct attempts (idempotent re-run)."""
        units = ctx.session.scalars(select(Unit).where(Unit.version_id == ctx.version.id)).all()
        for u in units:
            flags = dict(u.quality_flags or {})
            if PARSED_KEY in flags:
                u.blocks = flags.pop(PARSED_KEY)
                u.quality_flags = flags
            u.needs_review = False
            ctx.session.execute(
                delete(ExtractionAttempt).where(
                    ExtractionAttempt.unit_id == u.id,
                    ExtractionAttempt.path != ExtractionPath.DIRECT,
                )
            )
        ctx.session.flush()

    def run(self, ctx: StageContext) -> None:
        """Process every unit of the version."""
        v = ctx.version
        units = ctx.session.scalars(
            select(Unit).where(Unit.version_id == v.id).order_by(Unit.ordinal)
        ).all()
        needs_ocr = any(
            not u.has_text_layer
            or any(b.get("kind") == "image" or _is_empty_table(b) for b in u.blocks)
            for u in units
        )
        if needs_ocr:
            set_status(v, VersionStatus.OCR)
        lang = detect_language(" ".join(u.markdown[:500] for u in units)) or "ar"
        alt_cache: dict[str, Any] = {}
        for u in units:
            self._process(ctx, u, lang, alt_cache)
        ctx.session.flush()

    # -------------------------------------------------------------- per unit
    def _record(
        self,
        ctx: StageContext,
        u: Unit,
        path: ExtractionPath,
        engine: str,
        text: str,
        q: Quality | None,
        ms: int,
        chosen: bool = False,
        error: str | None = None,
        scope: str = "unit",
    ) -> None:
        """Store one attempt; ``scope`` is "unit" (whole unit) or "region" (one image)."""
        flags: dict[str, Any] = {"scope": scope}
        if q:
            flags |= {"signals": q.signals, "reasons": q.reasons}
        ctx.session.add(
            ExtractionAttempt(
                unit_id=u.id,
                path=path,
                engine=engine,
                text=text,
                quality_score=q.score if q else None,
                quality_flags=flags,
                duration_ms=ms,
                chosen=chosen,
                error=error,
            )
        )

    def _process(self, ctx: StageContext, u: Unit, lang: str, alt_cache: dict[str, Any]) -> None:
        cfg = ctx.settings.quality
        parsed: list[dict[str, Any]] = list(u.blocks or [])
        flags = dict(u.quality_flags or {})
        flags[PARSED_KEY] = parsed
        is_table_unit = u.unit_type.value == "sheet"
        page_area = (flags.get("page_w_pt") or 0) * (flags.get("page_h_pt") or 0) or None
        blocks = [dict(b) for b in parsed]
        for b in blocks:  # pictures detected as empty tables (e.g. a scanned table image)
            if _is_empty_table(b):
                b["kind"], b["rows"] = "image", None
        path = ExtractionPath.DIRECT
        chosen_q: Quality | None = None

        text_blocks = [b for b in blocks if b.get("kind") != "image"]
        if (
            u.has_text_layer
            and not _plain(text_blocks).strip()
            and u.unit_type.value == "page"
            and u.page
        ):
            # The PDF has a text layer but the primary extractor returned nothing: the
            # second extractors read that layer exactly and cost far less than OCR.
            alt = self._second_extractors(ctx, u, cfg, page_area, alt_cache)
            if alt is not None and alt[1].ok:
                blocks, chosen_q, path = alt[0], alt[1], ExtractionPath.SECOND
        elif u.has_text_layer and _plain(text_blocks).strip():
            q_direct = self._assess(_plain(text_blocks), cfg, page_area, is_table_unit)
            repaired, n_fixes = repair_payload(blocks, pdf=u.unit_type.value == "page")
            if not repair_trustworthy(_plain(text_blocks)):
                n_fixes = 0  # systemic reversal: fall back instead of patching marker words
            q_rep = (
                self._assess(
                    _plain([b for b in repaired if b.get("kind") != "image"]),
                    cfg,
                    page_area,
                    is_table_unit,
                )
                if n_fixes
                else None
            )
            if q_rep is not None and q_rep.score >= q_direct.score:
                blocks, chosen_q = repaired, q_rep
                flags["repairs"] = n_fixes
                self._record(
                    ctx,
                    u,
                    ExtractionPath.DIRECT,
                    "direct+repair",
                    _plain(repaired),
                    q_rep,
                    0,
                    chosen=True,
                )
            else:
                chosen_q = q_direct
            if not chosen_q.ok and u.unit_type.value == "page" and u.page:
                alt = self._second_extractors(ctx, u, cfg, page_area, alt_cache)
                if alt is not None and alt[1].score > chosen_q.score:
                    blocks, chosen_q, path = alt[0], alt[1], ExtractionPath.SECOND

        # Corrupted Arabic text layer guard (opt-in): a page can score well lexically but
        # contain unreadable split/dotless glyphs, which blocks whole-page OCR. When flagged,
        # force the OCR fallback so the real text can be recovered.
        corruption_flagged = False
        corruption_signals: dict[str, Any] = {}
        if (
            cfg.arabic_corruption_guard
            and u.has_text_layer
            and u.unit_type.value == "page"
            and chosen_q is not None
            and chosen_q.ok
        ):
            cand = _plain([b for b in blocks if b.get("kind") != "image"])
            corruption_flagged, corruption_signals, corruption_reasons = detect_corrupted_arabic(
                cand,
                min_arabic_chars=cfg.arabic_corruption_min_chars,
                max_dotless_pct=cfg.arabic_corruption_max_dotless_pct,
                max_persian_pct=cfg.arabic_corruption_max_persian_pct,
                max_single_token_pct=cfg.arabic_corruption_max_single_token_pct,
                max_short_token_pct=cfg.arabic_corruption_max_short_token_pct,
                max_tokens_per_100_chars=cfg.arabic_corruption_max_tokens_per_100_chars,
            )
            if corruption_flagged:
                flags["corruption_guard"] = {"flagged": True, "signals": corruption_signals, "reasons": corruption_reasons}
                # mark as not-ok so the normal OCR fallback runs below
                chosen_q = Quality(
                    min(chosen_q.score, cfg.min_score - 0.01),
                    False,
                    {**chosen_q.signals, **{k: v for k, v in corruption_signals.items() if isinstance(v, (int, float))}},
                    list(dict.fromkeys(chosen_q.reasons + ["suspected_corrupted_arabic_text_layer"] + corruption_reasons)),
                )
                ctx.stats["corrupted_arabic_pages"] += 1
            else:
                flags["corruption_guard"] = {"flagged": False, "signals": corruption_signals}

        if (chosen_q is None or not chosen_q.ok) and u.image_key and u.unit_type.value == "page":
            ocr_blocks, q_ocr = self._ocr_page(ctx, u, cfg, page_area, lang)
            if q_ocr is not None and (chosen_q is None or q_ocr.score > chosen_q.score):
                blocks, chosen_q, path = ocr_blocks, q_ocr, ExtractionPath.OCR
            elif corruption_flagged and chosen_q is not None and not chosen_q.ok:
                # OCR unavailable/failed but we know the text is corrupted: keep it flagged.
                pass

        image_texts, vision_used = self._image_regions(ctx, u, blocks, lang, flags)
        if (chosen_q is None or not chosen_q.ok) and image_texts:
            q_img = assess(image_texts, min_score=cfg.min_score)
            vision_only = (
                vision_used
                and not _plain(
                    [b for b in blocks if b.get("kind") != "image" or b.get("ocr")]
                ).strip()
            )
            if q_img.ok or vision_used:
                chosen_q = (
                    q_img
                    if q_img.ok
                    else Quality(cfg.min_score, True, q_img.signals, ["vision description"])
                )
                path = ExtractionPath.VISION if vision_only else ExtractionPath.OCR

        readable = chosen_q is not None and chosen_q.ok
        u.blocks = blocks
        u.markdown = ParsedUnit(
            kind=u.unit_type.value,
            blocks=[Block.model_validate(b) for b in blocks],
        ).markdown()
        u.extraction_path = path if readable else ExtractionPath.NONE
        u.quality_score = chosen_q.score if chosen_q else 0.0
        flags["quality"] = (
            {"signals": chosen_q.signals, "reasons": chosen_q.reasons}
            if chosen_q
            else {"reasons": ["no text"]}
        )
        u.quality_flags = flags
        u.needs_review = not readable
        ctx.stats[f"path:{u.extraction_path.value}"] += 1
        if u.needs_review:
            ctx.stats["needs_review_units"] += 1

    def _assess(self, text: str, cfg: Any, page_area: float | None, table: bool) -> Quality:
        q = assess(
            text,
            min_score=cfg.min_score,
            page_area_pt2=page_area,
            min_chars_per_page=cfg.min_chars_per_page,
        )
        if table:  # numbers dominate tables: judge only character sanity
            ok = q.signals.get("plausibility", 0) >= 0.9 and q.signals.get("mojibake", 0) < 0.002
            return Quality(q.score if ok else 0.0, ok, q.signals, q.reasons)
        return q

    def _second_extractors(
        self, ctx: StageContext, u: Unit, cfg: Any, page_area: float | None, cache: dict[str, Any]
    ) -> Any:
        src = ctx.storage.local_path(ctx.version.storage_key)
        primary = ctx.settings.parsing.pdf_primary_backend
        other: Literal["pypdfium2", "docling_parse"] = (
            "docling_parse" if primary == "pypdfium2" else "pypdfium2"
        )
        assert u.page is not None
        best = None
        t0 = time.perf_counter()
        try:
            if "docling_other" not in cache:
                cache["docling_other"] = parse_pdf(
                    src,
                    backend=other,
                    artifacts=ctx.settings.parsing.docling_artifacts_path,
                    dpi=72,
                    image_sink=None,
                )
            pu = cache["docling_other"].units[u.page - 1]
            alt_blocks = [b.model_dump(mode="json", exclude_none=True) for b in pu.blocks]
            q = self._assess(pu.plain_text(), cfg, page_area, False)
            self._record(
                ctx,
                u,
                ExtractionPath.SECOND,
                f"docling+{other}",
                pu.plain_text(),
                q,
                int((time.perf_counter() - t0) * 1000),
            )
            best = (alt_blocks, q)
        except Exception as exc:  # second extractor failing is not fatal
            self._record(
                ctx, u, ExtractionPath.SECOND, f"docling+{other}", "", None, 0, error=str(exc)[:500]
            )
        t0 = time.perf_counter()
        if "pdfium" not in cache:
            cache["pdfium"] = pdfium_page_texts(src)
        raw = cache["pdfium"][u.page - 1]
        if repair_trustworthy(raw):  # systemic reversal is not patched (see quality.py)
            raw, _ = repair_arabic(raw)
        q = self._assess(raw, cfg, page_area, False)
        self._record(
            ctx,
            u,
            ExtractionPath.SECOND,
            "pdfium+repair",
            raw,
            q,
            int((time.perf_counter() - t0) * 1000),
        )
        # Ties go to pdfium+repair: Docling's other backend detaches "ال" from Arabic words
        # (D-016), which the quality signals cannot always see.
        if best is None or q.score >= best[1].score:
            best = ([{"kind": "paragraph", "text": raw}], q)
        return best

    def _ocr_page(
        self, ctx: StageContext, u: Unit, cfg: Any, page_area: float | None, lang: str
    ) -> tuple[list[dict[str, Any]], Quality | None]:
        assert u.image_key is not None
        image = Image.open(ctx.storage.local_path(u.image_key))
        t0 = time.perf_counter()
        try:
            r = self.ocr().read(image)
        except Exception as exc:
            self._record(
                ctx,
                u,
                ExtractionPath.OCR,
                self.ocr().name,
                "",
                None,
                0,
                error=f"{type(exc).__name__}: {exc}"[:500],
            )
            return [], None
        q = assess(r.text, min_score=cfg.min_score)
        self._record(
            ctx,
            u,
            ExtractionPath.OCR,
            r.engine,
            r.text,
            q,
            int((time.perf_counter() - t0) * 1000),
            chosen=q.ok,
        )
        ctx.stats["ocr_pages"] += 1
        return [{"kind": "paragraph", "text": r.text, "ocr": True}], q

    def _image_regions(
        self,
        ctx: StageContext,
        u: Unit,
        blocks: list[dict[str, Any]],
        lang: str,
        flags: dict[str, Any],
    ) -> tuple[str, bool]:
        """OCR (+ vision) every image block; fills block text. Returns (all text, vision used)."""
        texts: list[str] = []
        vision_used = False
        page_img: Image.Image | None = None
        for b in blocks:
            if b.get("kind") != "image" or b.get("ocr"):
                continue
            image: Image.Image | None = None
            if b.get("image_key"):
                image = Image.open(ctx.storage.local_path(b["image_key"]))
            elif b.get("bbox") and u.image_key:
                if page_img is None:
                    page_img = Image.open(ctx.storage.local_path(u.image_key))
                image = _crop(page_img, b["bbox"], flags)
            if image is None or min(image.size) < 24:
                continue
            t0 = time.perf_counter()
            parts: list[str] = []
            try:
                r = self.ocr().read(image)
                ocr_text = r.text
                self._record(
                    ctx,
                    u,
                    ExtractionPath.OCR,
                    r.engine,
                    ocr_text,
                    assess(ocr_text),
                    int((time.perf_counter() - t0) * 1000),
                    scope="region",
                )
                ctx.stats["ocr_images"] += 1
            except Exception as exc:
                ocr_text = ""
                self._record(
                    ctx,
                    u,
                    ExtractionPath.OCR,
                    "ocr",
                    "",
                    None,
                    0,
                    error=f"{type(exc).__name__}: {exc}"[:500],
                    scope="region",
                )
            if ocr_text.strip():
                parts.append(f"{IMAGE_LABEL.get(lang, IMAGE_LABEL['ar'])} {ocr_text}")
            vis = self.vision()
            words = len(ocr_text.split())
            if vis is not None and words < ctx.settings.vlm.describe_below_words:
                t1 = time.perf_counter()
                try:
                    d = vis.describe(image, lang, ocr_text)
                    if d.text.strip():
                        parts.append(f"{VISION_LABEL.get(lang, VISION_LABEL['ar'])} {d.text}")
                        vision_used = True
                    self._record(
                        ctx,
                        u,
                        ExtractionPath.VISION,
                        d.engine,
                        d.text,
                        None,
                        int((time.perf_counter() - t1) * 1000),
                        scope="region",
                    )
                    ctx.stats["vision_images"] += 1
                except Exception as exc:
                    self._record(
                        ctx,
                        u,
                        ExtractionPath.VISION,
                        vis.name,
                        "",
                        None,
                        0,
                        error=f"{type(exc).__name__}: {exc}"[:500],
                        scope="region",
                    )
            b["text"] = "\n".join(parts)
            b["ocr"] = True
            if b["text"]:
                texts.append(b["text"])
        return "\n".join(texts), vision_used


def _crop(page: Image.Image, bbox: list[float], flags: dict[str, Any]) -> Image.Image | None:
    w_pt, h_pt = flags.get("page_w_pt"), flags.get("page_h_pt")
    if not w_pt or not h_pt:
        return None
    sx, sy = page.width / w_pt, page.height / h_pt
    left, top, right, bottom = bbox
    box = (
        max(0, int(left * sx) - 4),
        max(0, int(top * sy) - 4),
        min(page.width, int(right * sx) + 4),
        min(page.height, int(bottom * sy) + 4),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return page.crop(box)
