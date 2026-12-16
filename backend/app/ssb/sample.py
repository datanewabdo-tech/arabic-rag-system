"""Read-only access to the SSB RAG sample directory and its mapping to RAG documents.

The sample is the generated directory (never the RAR): ``documents.jsonl`` is the
canonical record source (every category JSONL is an exact copy of its records,
verified in ``docs/SSB_SAMPLE_ASSESSMENT.md``), ``vessels/fixes.csv`` is the
canonical AIS source, ``reports/`` holds the generated reports and the top-level
Markdown/SQL files are the documentation.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_ROOT = Path(r"D:\Rag project\CHINA\SSB-RAG-Sample")

#: Record kinds ingested as narrative knowledge (the rest are point/structured
#: data or operational metadata; see the assessment).
NARRATIVE_KINDS = {
    "news",
    "telegram",
    "taranis",
    "strike",
    "conflict",
    "maritime",
    "alert",
}
NARRATIVE_COLLECTIONS = {
    "vessel_events",
    "ship_sightings",
    "map_events",
    "vessels",
    "screening_alert_state",
}
#: Operational collection health rows: stored, never offered as knowledge.
OPERATIONAL_COLLECTIONS = {"source_runs"}

#: Reports that are a rendered duplicate of another report (documented decision).
DUPLICATE_REPORTS = {
    # text export of the weekly DOCX (same vocabulary: EN 350/350, AR 579 shared)
    "SSB-maritime-weekly-2026-11-17_2026-11-23-en.txt",
    "SSB-maritime-weekly-2026-11-17_2026-11-23-ar.txt",
    # rendered PDF of the screening guide DOCX
    "SSB-screening-guide-ar-en.pdf",
}
DOCUMENTATION = ("README.md", "DATA_DICTIONARY.md", "schema.sql")


def sample_root(path: str | Path | None = None) -> Path:
    """The sample directory, validated (never silently substituted)."""
    root = Path(path) if path else DEFAULT_ROOT
    if not root.is_dir():
        raise FileNotFoundError(f"SSB sample directory not found: {root}")
    if not (root / "documents.jsonl").is_file():
        raise FileNotFoundError(f"not an SSB sample (documents.jsonl missing): {root}")
    return root


@dataclass(frozen=True)
class SsbRecord:
    """One SSB record with its provenance."""

    id: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def collection(self) -> str:
        return str(self.metadata.get("collection") or "")

    @property
    def kind(self) -> str:
        return str(self.metadata.get("kind") or "")

    @property
    def document_key(self) -> str:
        """Stable RAG identity: the original SSB id, never the file name."""
        return f"ssb:{self.id}"

    def title(self) -> str:
        parts = ["SSB", self.collection or "record"]
        if self.kind:
            parts.append(self.kind)
        when = (self.metadata.get("occurred_at") or self.metadata.get("recorded_at") or "")[:10]
        if when:
            parts.append(when)
        source = self.metadata.get("source")
        if source:
            parts.append(f"- {source}")
        return " ".join(parts)

    def file_name(self) -> str:
        base = re.sub(r"[^A-Za-z0-9._-]+", "_", self.id).strip("_.") or "record"
        return f"{base[:180]}.md"

    def markdown(self) -> str:
        """Provenance header + the original text, unchanged."""
        m = self.metadata
        lines = [f"SSB id: {self.id}"]
        loc = " · ".join(
            x
            for x in (
                f"Collection: {m.get('collection')}" if m.get("collection") else "",
                f"Kind: {m.get('kind')}" if m.get("kind") else "",
                f"Source: {m.get('source')}" if m.get("source") else "",
            )
            if x
        )
        if loc:
            lines.append(loc)
        times = " · ".join(
            x
            for x in (
                f"Occurred at: {m['occurred_at']}" if m.get("occurred_at") else "",
                f"Recorded at: {m['recorded_at']}" if m.get("recorded_at") else "",
            )
            if x
        )
        if times:
            lines.append(times)
        geo = " · ".join(
            x
            for x in (
                f"Location: {m.get('lat')}, {m.get('lon')}" if m.get("lat") is not None else "",
                f"Theater: {m['theater']}" if m.get("theater") else "",
                f"URL: {m['url']}" if m.get("url") else "",
            )
            if x
        )
        if geo:
            lines.append(geo)
        ids = " · ".join(
            x
            for x in (
                f"Vessel key: {m['vessel_key']}" if m.get("vessel_key") else "",
                f"MMSI: {m['mmsi']}" if m.get("mmsi") else "",
                f"IMO: {m['imo']}" if m.get("imo") else "",
            )
            if x
        )
        if ids:
            lines.append(ids)
        return "\n".join(lines) + "\n\n" + (self.text or "").strip() + "\n"

    def file_metadata(self) -> dict[str, Any]:
        """Provenance stored on the RAG version (never a translation)."""
        keep = (
            "collection",
            "kind",
            "source",
            "occurred_at",
            "recorded_at",
            "lat",
            "lon",
            "theater",
            "url",
            "external_id",
            "origin",
            "vessel_key",
            "mmsi",
            "imo",
            "name",
            "category",
            "place",
            "severity",
            "cls",
            "signature",
            "job",
            "last_ok_at",
        )
        ssb = {k: self.metadata.get(k) for k in keep if self.metadata.get(k) not in (None, "")}
        return {"corpus": "ssb", "ssb": {**ssb, "id": self.id, "sample_file": "documents.jsonl"}}


def iter_documents(
    root: Path,
    *,
    kinds: Sequence[str] | None = None,
    collections: Sequence[str] | None = None,
    limit: int | None = None,
) -> Iterator[SsbRecord]:
    """Records of ``documents.jsonl`` matching the filters.

    ``limit`` keeps an evenly spaced subset (not the first N): the sample itself
    is spread over the whole time range, so a stride keeps that spread.
    """
    selected: list[SsbRecord] = []
    with (root / "documents.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            d = json.loads(line)
            rec = SsbRecord(str(d["id"]), str(d.get("text") or ""), dict(d.get("metadata") or {}))
            if kinds is not None and rec.kind not in kinds:
                continue
            if collections is not None and rec.collection not in collections:
                continue
            if not rec.text.strip():
                continue
            selected.append(rec)
    if limit is not None and len(selected) > limit:
        step = len(selected) / limit
        selected = [selected[int(i * step)] for i in range(limit)]
    yield from selected


def canonical_reports(root: Path) -> list[Path]:
    """Report files to ingest (the documented duplicates are skipped)."""
    out = []
    for p in sorted((root / "reports").iterdir()):
        if p.name == "README.md":  # documentation, ingested separately
            continue
        if p.name in DUPLICATE_REPORTS:
            continue
        if p.suffix.lower() in {".docx", ".pdf", ".txt"}:
            out.append(p)
    return out


def documentation_files(root: Path) -> list[Path]:
    """Top-level documentation that must stay searchable."""
    return [root / n for n in DOCUMENTATION if (root / n).is_file()] + [
        root / "reports" / "README.md"
    ]


def fixes_path(root: Path) -> Path:
    return root / "vessels" / "fixes.csv"


def read_fixes(root: Path) -> list[dict[str, str]]:
    """Raw AIS fix rows (the canonical structured AIS source)."""
    with fixes_path(root).open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def manifest(root: Path) -> dict[str, Any]:
    return json.loads((root / "manifest.json").read_text(encoding="utf-8"))


def records_to_csv(records: Sequence[SsbRecord], out: Path) -> int:
    """Flatten records' metadata into a CSV table (scalars; nested values as JSON)."""
    rows: list[dict[str, Any]] = []
    columns: list[str] = []
    for rec in records:
        row: dict[str, Any] = {"id": rec.id}
        for k, v in rec.metadata.items():
            if isinstance(v, dict | list):
                if not v:
                    continue
                v = json.dumps(v, ensure_ascii=False)
            row[k] = v
        rows.append(row)
        for k in row:
            if k not in columns:
                columns.append(k)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)
    return len(rows)
