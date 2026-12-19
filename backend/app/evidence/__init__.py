"""Evidence-first answer model: typed evidence, coverage and the ledger (Phase 3.4)."""

from app.evidence.model import (
    Coverage,
    EvidenceItem,
    EvidenceLedger,
    FactType,
    Provenance,
)
from app.evidence.verify import Verification, verify_answer

__all__ = [
    "Coverage",
    "EvidenceItem",
    "EvidenceLedger",
    "FactType",
    "Provenance",
    "Verification",
    "verify_answer",
]
