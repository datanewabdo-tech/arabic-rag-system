"""Typed tool catalogue: stable names, validated inputs, limits, permissions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


class EmptyInput(BaseModel):
    """No parameters."""


class IdentifierInput(BaseModel):
    """A vessel identifier or an exact name."""

    value: str = Field(min_length=1, max_length=128)
    kind: Literal["mmsi", "imo", "name"] | None = None


class WindowInput(BaseModel):
    """Bounded proximity search parameters."""

    hours: float = Field(default=24, gt=0, le=168)
    minutes: float = Field(default=30, gt=0, le=720)
    radius_km: float = Field(default=2, gt=0, le=500)


class SearchInput(BaseModel):
    """Document search parameters."""

    query: str = Field(min_length=1, max_length=1000)
    k: int = Field(default=6, ge=1, le=12)


@dataclass(frozen=True)
class ToolSpec:
    """Contract every tool must declare."""

    name: str
    lane: str  # document | maritime | evidence
    description: str
    input_model: type[BaseModel]
    output_kind: str
    permission: str = "chat"
    max_results: int = 20
    read_only: bool = True
    timeout_s: float = 60.0


TOOLS: dict[str, ToolSpec] = {
    "search_documents": ToolSpec(
        "search_documents",
        "document",
        "Hybrid retrieval over the permitted documents; returns cited passages.",
        SearchInput,
        "passages",
    ),
    "exact_identifier": ToolSpec(
        "exact_identifier",
        "maritime",
        "Resolve an MMSI/IMO/name against the tracked-vessel records.",
        IdentifierInput,
        "identity",
    ),
    "vessel_inventory": ToolSpec(
        "vessel_inventory",
        "maritime",
        "Deterministic vessel/identifier inventory with separate categories.",
        EmptyInput,
        "inventory",
        max_results=200,
    ),
    "vessel_history": ToolSpec(
        "vessel_history",
        "maritime",
        "AIS positions and movement summary for one vessel.",
        IdentifierInput,
        "movement",
        max_results=20,
    ),
    "nearby_vessels": ToolSpec(
        "nearby_vessels",
        "maritime",
        "Bounded all-vessel proximity search; possible associations only.",
        WindowInput,
        "associations",
    ),
    "vessel_events": ToolSpec(
        "vessel_events",
        "maritime",
        "Vessel events matched by exact identifier.",
        IdentifierInput,
        "events",
    ),
    "identity_conflicts": ToolSpec(
        "identity_conflicts",
        "evidence",
        "Identifier components with conflicting MMSI/IMO.",
        EmptyInput,
        "conflicts",
    ),
    "dataset_inventory": ToolSpec(
        "dataset_inventory",
        "evidence",
        "Ingested and not-ingested SSB dataset families.",
        EmptyInput,
        "datasets",
        max_results=60,
    ),
    "coverage_check": ToolSpec(
        "coverage_check",
        "evidence",
        "Verified temporal coverage per dataset and timestamp field.",
        IdentifierInput,
        "coverage",
    ),
}
