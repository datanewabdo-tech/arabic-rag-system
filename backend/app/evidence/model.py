"""Typed evidence, provenance, coverage and the request-scoped evidence ledger.

Nothing here is stored in a new database: the ledger is an in-memory object for
one request, as the Phase 3.4 directive requires.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class FactType(StrEnum):
    """How a fact was obtained - never to be mixed in presentation."""

    OBSERVED = "OBSERVED"
    CALCULATED = "CALCULATED"
    INFERRED = "INFERRED"
    HYPOTHESIS = "HYPOTHESIS"


@dataclass(frozen=True)
class Provenance:
    """Enough to reproduce where one evidence item came from."""

    corpus: str = ""
    dataset: str = ""
    document_id: str = ""
    source_record_id: str = ""
    file_name: str = ""
    page: int | None = None
    table: str = ""
    row: str = ""
    column: str = ""
    source_hash: str = ""
    extraction_method: str = ""
    quality: float | None = None
    ingested_at: datetime | None = None

    def ref(self) -> str:
        """Short human-readable source reference."""
        parts = [self.file_name or self.dataset or self.corpus or "source"]
        if self.page:
            parts.append(f"page {self.page}")
        if self.table:
            parts.append(f"table {self.table}")
        if self.row:
            parts.append(f"row {self.row}")
        if self.source_record_id:
            parts.append(f"record {self.source_record_id}")
        return " - ".join(parts)


@dataclass
class EvidenceItem:
    """One verifiable fact with its type, time and provenance."""

    fact_type: FactType
    subject: str
    predicate: str
    value: Any
    unit: str = ""
    valid_time: datetime | None = None
    recorded_at: datetime | None = None
    provenance: Provenance = field(default_factory=Provenance)
    status: str = "confirmed"
    quality: float | None = None
    id: str = field(default_factory=lambda: f"ev-{uuid.uuid4().hex[:10]}")

    def numbers(self) -> set[str]:
        from app.generation.safety import numbers

        return set(numbers(str(self.value)))

    def identifiers(self) -> set[str]:
        """IMO/MMSI-like identifiers in the value (validated by the caller)."""
        import re

        return set(re.findall(r"\b\d{7,9}\b", str(self.value)))


@dataclass
class Coverage:
    """What a query asked for versus what the data could provide."""

    subject_requested: str = ""
    subject_matched: str = ""
    time_requested: tuple[datetime | None, datetime | None] = (None, None)
    time_available: tuple[datetime | None, datetime | None] = (None, None)
    area_requested: str = ""
    area_available: str = ""
    datasets_examined: list[str] = field(default_factory=list)
    records_considered: int = 0
    result_limit: int | None = None
    truncated: bool = False
    missing_sources: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def statements(self, lang: str = "en") -> list[str]:
        """Short limitation lines for the answer (only what is actually known)."""
        ar = lang == "ar"
        out: list[str] = []
        if self.datasets_examined:
            out.append(
                ("مجموعات البيانات المفحوصة: " if ar else "Datasets examined: ")
                + ", ".join(self.datasets_examined)
            )
        if self.records_considered:
            out.append(
                ("السجلات التي جرى النظر فيها: " if ar else "Records considered: ")
                + str(self.records_considered)
            )
        if self.time_available[0] and self.time_available[1]:
            out.append(
                ("التغطية الزمنية المتاحة: " if ar else "Available time coverage: ")
                + f"{self.time_available[0]:%Y-%m-%d %H:%M} - {self.time_available[1]:%Y-%m-%d %H:%M} UTC"
            )
        if self.truncated:
            out.append(
                ("النتائج مقتطعة عند الحد الأقصى." if ar else "Results were capped at the limit.")
            )
        if self.missing_sources:
            out.append(
                ("مصادر غير مُدخلة: " if ar else "Not ingested: ")
                + ", ".join(self.missing_sources[:12])
            )
        out.extend(self.limitations)
        return out


@dataclass
class EvidenceLedger:
    """Every evidence item behind one answer, with its coverage."""

    items: list[EvidenceItem] = field(default_factory=list)
    coverage: Coverage | None = None

    def add(
        self,
        fact_type: FactType | str,
        subject: str,
        predicate: str,
        value: Any,
        *,
        unit: str = "",
        valid_time: datetime | None = None,
        recorded_at: datetime | None = None,
        provenance: Provenance | None = None,
        status: str = "confirmed",
        quality: float | None = None,
    ) -> EvidenceItem:
        item = EvidenceItem(
            fact_type=FactType(fact_type),
            subject=subject,
            predicate=predicate,
            value=value,
            unit=unit,
            valid_time=valid_time,
            recorded_at=recorded_at,
            provenance=provenance or Provenance(),
            status=status,
            quality=quality,
        )
        self.items.append(item)
        return item

    def by_subject(self, subject: str) -> list[EvidenceItem]:
        key = subject.casefold()
        return [i for i in self.items if key in i.subject.casefold()]

    def by_type(self, fact_type: FactType) -> list[EvidenceItem]:
        return [i for i in self.items if i.fact_type == fact_type]

    def numbers(self) -> set[str]:
        out: set[str] = set()
        for i in self.items:
            out |= i.numbers()
        return out

    def identifiers(self) -> set[str]:
        out: set[str] = set()
        for i in self.items:
            out |= i.identifiers()
        return out

    def source_count(self) -> int:
        return len({i.provenance.ref() for i in self.items if i.provenance.ref()})

    def summary(self) -> dict[str, Any]:
        from collections import Counter

        return {
            "items": len(self.items),
            "by_fact_type": dict(Counter(i.fact_type.value for i in self.items)),
            "by_status": dict(Counter(i.status for i in self.items)),
            "sources": sorted({i.provenance.ref() for i in self.items}),
            "coverage": None if self.coverage is None else self.coverage.statements(),
        }
