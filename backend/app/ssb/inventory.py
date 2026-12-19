"""Deterministic SSB vessel and identifier inventory.

Reads the SSB structured tables the caller may access (via the existing
document-role permissions), extracts vessel names, MMSI, IMO and callsigns with
their source provenance, validates them conservatively, and separates:

* confirmed identifier evidence (a valid MMSI/IMO, or an explicit source key),
* name-only mentions (a name never establishes identity),
* possible matches (an exact name shared with one confirmed identity, labelled
  as a lead, never merged),
* identity conflicts (one component with several MMSI or IMO),
* invalid identifier observations (kept, never merged),
* unresolved observations.

No semantic search, no LLM, no new database table: every count comes from the
stored records. The LLM may only phrase these results.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import duckdb
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.db.models import Document, DocumentRole, DocumentVersion, TableRecord
from app.ingestion.stages.tables import duckdb_key
from app.services.rbac import ssb_role_ids
from app.services.storage import LocalStorage
from app.ssb.structured import parse_time

#: Structured table document -> dataset name used in the inventory.
TABLE_DATASETS: dict[str, str] = {
    "ssb:table:fixes": "fixes",
    "ssb:table:tracked-vessels": "tracked-vessels",
    "ssb:table:vessel-events": "vessel-events",
    "ssb:table:ship-sightings": "ship-sightings",
    "ssb:table:ais-contacts": "ais-contacts",
    "ssb:table:area-contacts": "area-contacts",
    "ssb:table:screening-state": "screening-state",
    "ssb:table:map-events": "map-events",
}

#: Column aliases (lower-case) per concept. Actual schemas, not assumptions.
_COL_MMSI = ("mmsi",)
_COL_IMO = ("imo",)
_COL_NAME = ("name", "ship", "vessel_name")
_COL_CALLSIGN = ("callsign",)
_COL_KEY = ("vessel_key", "key")
_COL_TIME = (
    "at",
    "occurred_at",
    "position_at",
    "seen",
    "last_observed_at",
    "first_observed_at",
    "updated_at",
    "posted_at",
    "last_seen_at",
    "first_seen",
    "seen_at",
    "recorded_at",
)
_COL_ID = ("id",)
_COL_HULL = ("hull",)

_MMSI_RE = re.compile(r"^\d{9}$")
_IMO_RE = re.compile(r"^\d{7}$")


# --------------------------------------------------------------------------- model
@dataclass(frozen=True)
class Identifier:
    """One identifier value, original and normalized, with its validation."""

    kind: str  # "mmsi" | "imo"
    original: str
    normalized: str
    valid: bool
    reason: str = ""


@dataclass
class Observation:
    """One source record that carries vessel information."""

    dataset: str
    record_id: str
    document_key: str
    file_name: str
    sheet: str
    table: str
    name_original: str | None = None
    name_normalized: str | None = None
    mmsi: Identifier | None = None
    imo: Identifier | None = None
    callsign: str | None = None
    hull: str | None = None
    observed_at: datetime | None = None
    identity_id: str | None = None
    classification: str = "UNRESOLVED"
    flags: list[str] = field(default_factory=list)

    def ids(self) -> list[Identifier]:
        return [i for i in (self.mmsi, self.imo) if i is not None]


@dataclass
class Identity:
    """A candidate vessel built only from shared valid identifiers."""

    inventory_id: str
    mmsi: set[str] = field(default_factory=set)
    imo: set[str] = field(default_factory=set)
    names: Counter[str] = field(default_factory=Counter)
    original_names: dict[str, str] = field(default_factory=dict)
    callsigns: set[str] = field(default_factory=set)
    datasets: set[str] = field(default_factory=set)
    observations: list[str] = field(default_factory=list)
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    status: str = "CONFIRMED_IDENTIFIER"

    def summary(self) -> dict[str, Any]:
        return {
            "inventory_id": self.inventory_id,
            "mmsi": sorted(self.mmsi),
            "imo": sorted(self.imo),
            "names": [self.original_names.get(n, n) for n in self.names],
            "datasets": sorted(self.datasets),
            "observations": len(self.observations),
            "first_seen": str(self.first_seen) if self.first_seen else None,
            "last_seen": str(self.last_seen) if self.last_seen else None,
            "status": self.status,
        }


@dataclass
class Inventory:
    """The complete deterministic result for one permission set."""

    observations: list[Observation] = field(default_factory=list)
    identities: dict[str, Identity] = field(default_factory=dict)
    name_index: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    name_originals: dict[str, str] = field(default_factory=dict)
    records_examined: int = 0
    rows_without_vessel_fields: int = 0
    datasets_seen: dict[str, int] = field(default_factory=dict)
    mmsi_values: dict[str, Identifier] = field(default_factory=dict)
    imo_values: dict[str, Identifier] = field(default_factory=dict)
    mmsi_rows: Counter[str] = field(default_factory=Counter)
    imo_rows: Counter[str] = field(default_factory=Counter)
    source_meta: dict[str, dict[str, str]] = field(default_factory=dict)

    # -------------------------------------------------------------- statistics
    def stats(self) -> dict[str, Any]:
        classes = Counter(o.classification for o in self.observations)
        valid_mmsi = sorted(k for k, v in self.mmsi_values.items() if v.valid)
        invalid_mmsi = sorted(k for k, v in self.mmsi_values.items() if not v.valid)
        valid_imo = sorted(k for k, v in self.imo_values.items() if v.valid)
        invalid_imo = sorted(k for k, v in self.imo_values.items() if not v.valid)
        conflicts = [i for i in self.identities.values() if i.status == "IDENTITY_CONFLICT"]
        confirmed = [i for i in self.identities.values() if i.status == "CONFIRMED_IDENTIFIER"]
        ambiguous = {n: sorted(v) for n, v in self.name_index.items() if len(v) > 1}
        return {
            "datasets_examined": len(self.datasets_seen),
            "dataset_rows": dict(sorted(self.datasets_seen.items())),
            "records_examined": self.records_examined,
            "rows_without_vessel_fields": self.rows_without_vessel_fields,
            "distinct_vessel_names": len(self.name_index),
            "mmsi": {
                "distinct": len(self.mmsi_values),
                "valid": len(valid_mmsi),
                "invalid": len(invalid_mmsi),
                "invalid_values": [
                    {
                        "value": v,
                        "original": self.mmsi_values[v].original,
                        "reason": self.mmsi_values[v].reason,
                    }
                    for v in invalid_mmsi
                ],
            },
            "imo": {
                "distinct": len(self.imo_values),
                "valid": len(valid_imo),
                "invalid": len(invalid_imo),
                "invalid_values": [
                    {
                        "value": v,
                        "original": self.imo_values[v].original,
                        "reason": self.imo_values[v].reason,
                    }
                    for v in invalid_imo
                ],
            },
            "identities": {
                "confirmed": len(confirmed),
                "conflicts": len(conflicts),
                "total_components": len(self.identities),
            },
            "observation_classes": dict(sorted(classes.items())),
            "name_only_rows": classes.get("NAME_ONLY_MENTION", 0),
            "possible_match_rows": classes.get("POSSIBLE_MATCH", 0),
            "invalid_identifier_rows": classes.get("INVALID_IDENTIFIER", 0),
            "unresolved_rows": classes.get("UNRESOLVED", 0),
            "ambiguous_names": len(ambiguous),
            "identities_in_multiple_datasets": sum(
                1 for i in self.identities.values() if len(i.datasets) > 1
            ),
        }


class UnionFind:
    """Deterministic union-find over identifier nodes."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # keep the lexicographically smaller root: stable inventory ids
            if rb < ra:
                ra, rb = rb, ra
            self.parent[rb] = ra

    def groups(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for x in list(self.parent):
            out[self.find(x)].add(x)
        return dict(out)


# --------------------------------------------------------------------- normalize
def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


_DIGIT_TRANS = str.maketrans(
    {
        **{chr(0x0660 + i): str(i) for i in range(10)},  # Arabic-Indic
        **{chr(0x06F0 + i): str(i) for i in range(10)},  # Persian / Urdu
    }
)


def western_digits(text: Any) -> str:
    """Arabic-Indic and Persian digits -> ASCII digits (other characters kept)."""
    return _text(text).translate(_DIGIT_TRANS)


def _digits(value: Any) -> tuple[str, str]:
    original = _text(value)
    if not original:
        return original, ""
    if isinstance(value, bool):
        return original, ""
    translated = original.translate(_DIGIT_TRANS)
    if isinstance(value, (int, float)) or re.fullmatch(r"-?\d+(?:\.0+)?", translated):
        return original, translated if translated.isdigit() else ""
    return original, "".join(ch for ch in translated if ch.isdigit())


def normalize_mmsi(value: Any) -> Identifier | None:
    """MMSI as text (leading zeros preserved); valid = exactly 9 digits."""
    if value is None or _text(value) == "":
        return None
    original, digits = _digits(value)
    if not digits:
        return Identifier("mmsi", original, "", False, "no_digits")
    if not _MMSI_RE.match(digits):
        return Identifier("mmsi", original, digits, False, f"{len(digits)}_digits")
    return Identifier("mmsi", original, digits, True)


def imo_check_digit(value: str) -> bool:
    """Standard IMO check digit: d7 = (d1*7 + d2*6 + ... + d6*2) mod 10."""
    if not _IMO_RE.match(value):
        return False
    d = [int(c) for c in value]
    return d[6] == sum(d[i] * (7 - i) for i in range(6)) % 10


def normalize_imo(value: Any) -> Identifier | None:
    """IMO as text; valid = 7 digits and a correct check digit."""
    if value is None or _text(value) == "":
        return None
    original, digits = _digits(value)
    if not digits:
        return Identifier("imo", original, "", False, "no_digits")
    if not _IMO_RE.match(digits):
        return Identifier("imo", original, digits, False, f"{len(digits)}_digits")
    if not imo_check_digit(digits):
        return Identifier("imo", original, digits, False, "bad_check_digit")
    return Identifier("imo", original, digits, True)


def normalize_name(value: Any) -> tuple[str | None, str | None]:
    """(original, normalized search form). NFKC + casefold + whitespace only."""
    if value is None:
        return None, None
    original = str(value).strip()
    if not original:
        return None, None
    normalized = unicodedata.normalize("NFKC", original)
    normalized = " ".join(normalized.split()).casefold()
    return original, normalized or None


def normalize_callsign(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    return re.sub(r"[\s\-]+", "", text).upper() or None


def parse_vessel_key(value: Any) -> tuple[str, str] | None:
    """``mmsi:636018325`` / ``imo:9162643`` -> (kind, value)."""
    text = _text(value).lower()
    for prefix in ("mmsi:", "imo:"):
        if text.startswith(prefix):
            return prefix[:-1], text[len(prefix) :].strip()
    return None


# ------------------------------------------------------------------------ load
#: Datasets that carry vessel names or identifiers (a cheap identity index).
NAME_INDEX_DATASETS = frozenset(
    {"tracked-vessels", "ais-contacts", "area-contacts", "ship-sightings"}
)


def load_source_rows(
    session: Session,
    roles: list[int],
    storage: LocalStorage,
    *,
    datasets: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Every row of the SSB structured tables the roles may read.

    One entry per row: ``dataset``, ``record_id``, document/file/sheet/table
    provenance and the raw ``row``. No rows for roles without grants.
    """
    if not roles:
        return []
    # SSB administrators (Phase 2.7 permission) see every SSB document; the
    # document-role filter below still applies to the resulting role set.
    roles = ssb_role_ids(session, roles)
    wanted = [
        key for key, name in TABLE_DATASETS.items() if datasets is None or name in datasets
    ]
    stmt = (
        select(TableRecord, DocumentVersion, Document)
        .join(DocumentVersion, DocumentVersion.id == TableRecord.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            Document.document_key.in_(wanted),
            DocumentVersion.is_latest.is_(True),
            # subquery: a document shared with several roles is read once
            Document.id.in_(
                select(DocumentRole.document_id).where(DocumentRole.role_id.in_(roles))
            ),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.document_key, TableRecord.id)
    )
    out: list[dict[str, Any]] = []
    for record, version, document in session.execute(stmt).all():
        path = storage.local_path(duckdb_key(version.id))
        if not path.exists():
            continue
        dataset = TABLE_DATASETS[document.document_key]
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{path.as_posix()}' AS v (READ_ONLY)")
            local = record.duckdb_table.split("_", 1)[1]
            cur = con.execute(f'SELECT * FROM v."{local}"')
            columns = [d[0] for d in cur.description or []]
            for i, r in enumerate(cur.fetchall(), 1):
                row = dict(zip(columns, r, strict=True))
                if str(row.get("is_total_row")).lower() == "true":
                    continue
                rid = _text(row.get("id")) or f"{dataset}:row:{i}"
                out.append(
                    {
                        "dataset": dataset,
                        "record_id": rid,
                        "document_key": document.document_key,
                        "document_id": str(document.id),
                        "version_id": str(version.id),
                        "file_name": version.file_name,
                        "sheet": record.sheet or "",
                        "table": record.duckdb_table,
                        "row": row,
                    }
                )
        finally:
            con.close()
    return out


#: Bounded per-process cache of the name index, keyed by (roles, permission fingerprint).
_NAME_INDEX_CACHE: dict[tuple[tuple[int, ...], str], Inventory] = {}
_NAME_INDEX_CACHE_LIMIT = 8


def _permission_fingerprint(session: Session) -> str:
    """Digest of the permission state the index depends on.

    Any document-role or role-permission change changes the digest, so a cached
    index can never outlive a permission change (no TTL guess needed).
    """
    import hashlib

    from app.db.models import RolePermission

    doc_roles = session.execute(select(DocumentRole.document_id, DocumentRole.role_id)).all()
    role_perms = session.execute(select(RolePermission.role_id, RolePermission.permission_id)).all()
    payload = repr(sorted((str(a), int(b)) for a, b in doc_roles)) + repr(
        sorted((int(a), int(b)) for a, b in role_perms)
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def name_identity_index(session: Session, roles: list[int], storage: LocalStorage) -> Inventory:
    """Small identity index (names, MMSI, IMO) for answer post-checks.

    Reads only the name/identifier-bearing datasets (no fixes or map-events scan),
    with the same permission filtering as the full inventory. Cached per process
    and invalidated by any permission change (fingerprint), bounded to 8 entries.
    """
    key = (tuple(sorted(roles)), _permission_fingerprint(session))
    cached = _NAME_INDEX_CACHE.get(key)
    if cached is not None:
        return cached
    inv = Inventory()
    for src in load_source_rows(session, roles, storage, datasets=set(NAME_INDEX_DATASETS)):
        inv.datasets_seen[src["dataset"]] = inv.datasets_seen.get(src["dataset"], 0) + 1
        obs = extract_observation(src)
        if obs is not None:
            observe(inv, obs)
    inv = assemble(inv)
    if len(_NAME_INDEX_CACHE) >= _NAME_INDEX_CACHE_LIMIT:
        _NAME_INDEX_CACHE.pop(next(iter(_NAME_INDEX_CACHE)))
    _NAME_INDEX_CACHE[key] = inv
    return inv


def _get(row: dict[str, Any], names: Iterable[str]) -> Any:
    lower = {str(k).lower(): k for k in row}
    for n in names:
        key = lower.get(n)
        if key is not None and row[key] not in (None, ""):
            return row[key]
    return None


def extract_observation(src: dict[str, Any]) -> Observation | None:
    """Vessel observation of one row, or None when the row has no vessel field."""
    row = src["row"]
    mmsi = normalize_mmsi(_get(row, _COL_MMSI))
    imo = normalize_imo(_get(row, _COL_IMO))
    name_original, name_normalized = normalize_name(_get(row, _COL_NAME))
    key = parse_vessel_key(_get(row, _COL_KEY))
    if key is not None:
        kind, value = key
        if kind == "mmsi" and mmsi is None:
            mmsi = normalize_mmsi(value)
        elif kind == "imo" and imo is None:
            imo = normalize_imo(value)
    callsign = normalize_callsign(_get(row, _COL_CALLSIGN))
    hull = _text(_get(row, _COL_HULL)) or None
    if mmsi is None and imo is None and name_normalized is None and not hull:
        return None
    return Observation(
        dataset=src["dataset"],
        record_id=src["record_id"],
        document_key=src["document_key"],
        file_name=src["file_name"],
        sheet=src["sheet"],
        table=src["table"],
        name_original=name_original,
        name_normalized=name_normalized,
        mmsi=mmsi,
        imo=imo,
        callsign=callsign,
        hull=hull,
        observed_at=parse_time(_get(row, _COL_TIME)),
    )


# ----------------------------------------------------------------------- build
def build_inventory(session: Session, roles: list[int], storage: LocalStorage) -> Inventory:
    """Load, extract, validate and classify the whole accessible SSB inventory."""
    sources = load_source_rows(session, roles, storage)
    inv = Inventory(records_examined=len(sources))
    for src in sources:
        inv.datasets_seen[src["dataset"]] = inv.datasets_seen.get(src["dataset"], 0) + 1
        inv.source_meta.setdefault(
            src["dataset"],
            {
                "file_name": src["file_name"],
                "version_id": src["version_id"],
                "document_id": src["document_id"],
                "document_key": src["document_key"],
                "sheet": src["sheet"],
            },
        )
        obs = extract_observation(src)
        if obs is None:
            inv.rows_without_vessel_fields += 1
            continue
        observe(inv, obs)

    return assemble(inv)


def observe(inv: Inventory, obs: Observation) -> None:
    """Add one observation to the raw identifier maps."""
    inv.observations.append(obs)
    if obs.mmsi is not None:
        k = obs.mmsi.normalized or obs.mmsi.original
        inv.mmsi_values.setdefault(k, obs.mmsi)
        inv.mmsi_rows[k] += 1
    if obs.imo is not None:
        k = obs.imo.normalized or obs.imo.original
        inv.imo_values.setdefault(k, obs.imo)
        inv.imo_rows[k] += 1
    if obs.name_normalized:
        inv.name_originals.setdefault(obs.name_normalized, obs.name_original or "")


def assemble(inv: Inventory) -> Inventory:
    """Identity components, conflicts and classification of collected observations."""
    uf = UnionFind()
    nodes: dict[int, list[str]] = {}
    for idx, obs in enumerate(inv.observations):
        own: list[str] = []
        if obs.mmsi is not None and obs.mmsi.valid:
            own.append(f"mmsi:{obs.mmsi.normalized}")
        if obs.imo is not None and obs.imo.valid:
            own.append(f"imo:{obs.imo.normalized}")
        nodes[idx] = own
        for n in own:
            uf.find(n)
        for a, b in pairwise(own):
            uf.union(a, b)
    root_of = {n: root for root, group in uf.groups().items() for n in group}

    # one identity per component of valid identifiers
    raw: dict[str, Identity] = {}
    for idx, obs in enumerate(inv.observations):
        if not nodes[idx]:
            continue
        root = root_of[nodes[idx][0]]
        ident = raw.setdefault(root, Identity(inventory_id=root))
        if obs.mmsi is not None and obs.mmsi.valid:
            ident.mmsi.add(obs.mmsi.normalized)
        if obs.imo is not None and obs.imo.valid:
            ident.imo.add(obs.imo.normalized)
        if obs.name_normalized:
            ident.names[obs.name_normalized] += 1
            if obs.name_original:
                ident.original_names.setdefault(obs.name_normalized, obs.name_original)
        if obs.callsign:
            ident.callsigns.add(obs.callsign)
        ident.datasets.add(obs.dataset)
        ident.observations.append(f"{obs.dataset}:{obs.record_id}")
        if obs.observed_at:
            ident.first_seen = min(filter(None, (ident.first_seen, obs.observed_at)))
            ident.last_seen = max(filter(None, (ident.last_seen, obs.observed_at)))
    # stable, human-readable ids: mmsi first, then imo
    for ident in raw.values():
        if ident.mmsi:
            ident.inventory_id = f"mmsi:{sorted(ident.mmsi)[0]}"
        elif ident.imo:
            ident.inventory_id = f"imo:{sorted(ident.imo)[0]}"
        ident.status = (
            "IDENTITY_CONFLICT"
            if len(ident.mmsi) > 1 or len(ident.imo) > 1
            else "CONFIRMED_IDENTIFIER"
        )
        inv.identities[ident.inventory_id] = ident
    by_root = {root: ident for root, ident in raw.items()}
    for idx, obs in enumerate(inv.observations):
        if nodes[idx]:
            obs.identity_id = by_root[root_of[nodes[idx][0]]].inventory_id

    for ident in inv.identities.values():
        for name in ident.names:
            inv.name_index[name].add(ident.inventory_id)

    for obs in inv.observations:
        flags: list[str] = []
        for ident in obs.ids():
            if ident.valid:
                continue
            flags.append(f"invalid_{ident.kind}")
        if obs.identity_id:
            ident_obj = inv.identities[obs.identity_id]
            obs.classification = (
                "IDENTITY_CONFLICT"
                if ident_obj.status == "IDENTITY_CONFLICT"
                else "CONFIRMED_IDENTIFIER"
            )
        elif flags:
            obs.classification = "INVALID_IDENTIFIER"
        elif obs.name_normalized:
            candidates = inv.name_index.get(obs.name_normalized) or set()
            if candidates:
                obs.classification = "POSSIBLE_MATCH"
                if len(candidates) > 1:
                    flags.append("ambiguous_name")
            else:
                obs.classification = "NAME_ONLY_MENTION"
        obs.flags = flags
    return inv


# ---------------------------------------------------------------------- render
def _num(v: int) -> str:
    return f"{v:,}"


def _scope(lang: str, not_ingested: list[str]) -> str:
    if lang == "ar":
        line = (
            "النطاق: سجلات SSB المُدخلة والمتاحة في هذا النظام فقط؛ "
            "وليست أرشيف SSB الكامل في النظام الأصلي."
        )
        if not_ingested:
            line += " مجموعات بيانات غير مُدخلة: " + ", ".join(not_ingested[:12]) + "."
        return line
    line = (
        "Scope: SSB records currently ingested and accessible in this system only; "
        "this is not the complete upstream SSB archive."
    )
    if not_ingested:
        line += " Not ingested: " + ", ".join(not_ingested[:12]) + "."
    return line


def _page_line(page: int, pages: int, lang: str, total: int, page_size: int) -> str:
    first = (page - 1) * page_size + 1 if total else 0
    last = min(page * page_size, total)
    if lang == "ar":
        return (
            f"يُعرض {first}-{last} من {_num(total)} (الصفحة {page} من {pages}). "
            'اطلب "الصفحة N" أو "الكل".'
        )
    return (
        f"Showing {first}-{last} of {_num(total)} (page {page} of {pages}). "
        'Ask for "page N" or "all".'
    )


@dataclass
class InventoryAnswer:
    """Rendered deterministic answer plus its provenance."""

    text: str
    sql: str
    source_dataset: str
    source_file: str = ""
    source_version: str = ""
    source_document: str = ""
    source_sheet: str = ""


def _page(items: list[Any], page: int, page_size: int) -> tuple[list[Any], int, int]:
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    return items[(page - 1) * page_size : page * page_size], page, pages


def identity_for_value(inv: Inventory, value: str) -> list[Identity]:
    """Identities whose valid MMSI/IMO or exact name appears in the value.

    Identifier tokens are matched whole (7-9 digit runs), names with word
    boundaries; several matches are returned as several candidates.
    """
    text = normalize_name(value)[1] or ""
    found: dict[str, Identity] = {}
    for token in re.findall(r"\d{7,9}", text):
        for ident in inv.identities.values():
            if token in ident.mmsi or token in ident.imo:
                found[ident.inventory_id] = ident
    if found:
        return [found[k] for k in sorted(found)]
    for ident in inv.identities.values():
        if any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text) for n in ident.names):
            found[ident.inventory_id] = ident
    return [found[k] for k in sorted(found)]


def _format_id(ident: Identity, lang: str) -> str:
    parts = []
    if ident.mmsi:
        parts.append("MMSI " + ", ".join(sorted(ident.mmsi)))
    if ident.imo:
        parts.append("IMO " + ", ".join(sorted(ident.imo)))
    return (", ".join(parts)) or ("غير محدد" if lang == "ar" else "no identifier")


def render(
    inv: Inventory,
    request: dict[str, Any],
    lang: str,
    *,
    page: int = 1,
    page_size: int | None = None,
    not_ingested: list[str] | None = None,
) -> InventoryAnswer:
    """Render one inventory request (kind + optional value) in Arabic or English."""
    ar = lang == "ar"
    not_ingested = not_ingested or []
    page_size = page_size or get_settings().ssb_inventory_page_size
    kind = request["kind"]
    value = request.get("value")
    stats = inv.stats()
    lines: list[str] = []
    source = "tracked-vessels"

    def scope() -> None:
        lines.append("")
        lines.append(_scope(lang, not_ingested))

    if kind == "names":
        source = "tracked-vessels"
        names = sorted(inv.name_index)
        paged, page, pages = _page(names, page, page_size)
        lines.append(
            f"أسماء السفن المميزة في السجلات المتاحة: {_num(len(names))}."
            if ar
            else f"Distinct vessel names in the accessible records: {_num(len(names))}."
        )
        for n in paged:
            ids = sorted(inv.name_index[n])
            datasets = sorted({d for i in ids for d in inv.identities[i].datasets})
            datasets += sorted(
                {
                    o.dataset
                    for o in inv.observations
                    if o.name_normalized == n and not o.identity_id
                }
            )
            original = inv.name_originals.get(n, n)
            label = original if original.casefold() == n else f"{original} [{n}]"
            lines.append(
                f"- {label}: {len(ids)} {'هوية' if ar else 'identities'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(sorted(set(datasets))) or '-'}"
            )
        lines.append(_page_line(page, pages, lang, len(names), page_size))
        scope()

    elif kind in {"mmsi", "imo"}:
        source = "fixes" if kind == "mmsi" else "tracked-vessels"
        values = sorted(
            k for k, v in (inv.mmsi_values if kind == "mmsi" else inv.imo_values).items() if v.valid
        )
        invalid = sorted(
            k
            for k, v in (inv.mmsi_values if kind == "mmsi" else inv.imo_values).items()
            if not v.valid
        )
        rows = inv.mmsi_rows if kind == "mmsi" else inv.imo_rows
        paged, page, pages = _page(values, page, page_size)
        title = "MMSI" if kind == "mmsi" else "IMO"
        lines.append(
            f"قيم {title} الصحيحة المميزة: {_num(len(values))}؛ غير صحيحة: {_num(len(invalid))}."
            if ar
            else f"Distinct valid {title} values: {_num(len(values))}; invalid: {_num(len(invalid))}."
        )
        for v in paged:
            idents = identity_for_value(inv, v)
            mmsis = sorted({m for i in idents for m in i.mmsi}) if kind == "imo" else [v]
            imos = sorted({m for i in idents for m in i.imo}) if kind == "mmsi" else [v]
            names = sorted({inv.name_originals.get(n, n) for i in idents for n in i.names})
            datasets = sorted({d for i in idents for d in i.datasets})
            lines.append(
                f"- {title} {v}: {_num(rows.get(v, 0))} {'سجلًا' if ar else 'records'}; "
                f"MMSI {', '.join(mmsis) or '-'}; IMO {', '.join(imos) or '-'}; "
                f"{'الأسماء' if ar else 'names'}: {', '.join(names[:4]) or '-'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(datasets) or '-'}"
            )
        if invalid:
            lines.append(
                "قيم غير صالحة (محفوظة وليست هوية): " + ", ".join(invalid[:12]) + "."
                if ar
                else "Invalid values (kept, never identity): " + ", ".join(invalid[:12]) + "."
            )
        lines.append(_page_line(page, pages, lang, len(values), page_size))
        scope()

    elif kind == "counts":
        source = "tracked-vessels"
        ident = stats["identities"]
        lines += [
            "لا يوجد رقم واحد للسفن: كل فئة منفصلة."
            if ar
            else "There is no single vessel total: each category is separate.",
            f"- {'السفن المؤكدة بالمعرّف' if ar else 'Confirmed vessels by identifier'}: {_num(ident['confirmed'])}",
            f"- {'تعارضات الهوية' if ar else 'Identity conflicts'}: {_num(ident['conflicts'])}",
            f"- {'ذكر بالاسم فقط' if ar else 'Name-only mentions'}: {_num(stats['name_only_rows'])} "
            f"({_num(len({o.name_normalized for o in inv.observations if o.classification == 'NAME_ONLY_MENTION' and o.name_normalized}))} "
            f"{'اسمًا بلا هوية' if ar else 'names with no identity'})",
            f"- {'مطابقة محتملة بالاسم' if ar else 'Possible name matches'}: {_num(stats['possible_match_rows'])}",
            f"- {'معرّفات غير صالحة' if ar else 'Invalid identifier observations'}: {_num(stats['invalid_identifier_rows'])}",
            f"- {'غير محسومة' if ar else 'Unresolved'}: {_num(stats['unresolved_rows'])}",
            "",
            (
                f"أُرقام المعرّفات: MMSI صالحة {stats['mmsi']['valid']} (غير صالحة {stats['mmsi']['invalid']})؛ "
                f"IMO صالحة {stats['imo']['valid']} (غير صالحة {stats['imo']['invalid']})؛ "
                f"أسماء مميزة {stats['distinct_vessel_names']}."
                if ar
                else f"Identifier values: valid MMSI {stats['mmsi']['valid']} (invalid {stats['mmsi']['invalid']}); "
                f"valid IMO {stats['imo']['valid']} (invalid {stats['imo']['invalid']}); "
                f"distinct names {stats['distinct_vessel_names']}."
            ),
        ]
        scope()

    elif kind == "vessel_datasets":
        source = "tracked-vessels"
        idents = identity_for_value(inv, value or "")
        if not idents:
            lines.append(
                f"لم أجد هوية مؤكدة أو اسمًا مطابقًا لـ {value!r}."
                if ar
                else f"No confirmed identity or matching name found for {value!r}."
            )
            # name-only mentions still have datasets
            name = normalize_name(value)[1]
            mentions = [o for o in inv.observations if name and o.name_normalized == name]
            if mentions:
                by_ds = Counter(o.dataset for o in mentions)
                lines.append(
                    "إلا أن الاسم ورد في: "
                    + ", ".join(f"{k} ({v})" for k, v in sorted(by_ds.items()))
                    if ar
                    else "The name does appear in: "
                    + ", ".join(f"{k} ({v})" for k, v in sorted(by_ds.items()))
                )
            scope()
        else:
            if len(idents) > 1:
                lines.append(
                    "عدة هويات تطابق الاسم: " + ", ".join(i.inventory_id for i in idents) + "."
                    if ar
                    else "Several identities match the name: "
                    + ", ".join(i.inventory_id for i in idents)
                    + "."
                )
            for ident in idents[:5]:
                lines.append(
                    f"الهوية {ident.inventory_id}: {_format_id(ident, lang)}؛ "
                    f"الأسماء: {', '.join(ident.names) or '-'}."
                    if ar
                    else f"Identity {ident.inventory_id}: {_format_id(ident, lang)}; "
                    f"names: {', '.join(ident.names) or '-'}."
                )
                by_ds = Counter(o.split(":", 1)[0] for o in ident.observations)
                for ds, n in sorted(by_ds.items()):
                    lines.append(f"  - {ds}: {n} {'سجلًا' if ar else 'records'}")
                if ident.first_seen:
                    lines.append(
                        f"  {'أول رصد' if ar else 'first'}: {ident.first_seen}؛ "
                        f"{'آخر رصد' if ar else 'last'}: {ident.last_seen}"
                    )
            scope()

    elif kind == "records":
        source = "fixes"
        obs = [
            o
            for o in inv.observations
            if value
            and (
                (o.mmsi and o.mmsi.normalized == re.sub(r"\D", "", value))
                or (o.imo and o.imo.normalized == re.sub(r"\D", "", value))
            )
        ]
        paged, page, pages = _page(obs, page, page_size)
        lines.append(
            f"السجلات التي تحتوي {value}: {_num(len(obs))}."
            if ar
            else f"Records containing {value}: {_num(len(obs))}."
        )
        for o in paged:
            lines.append(
                f"- {o.dataset} [{o.record_id}] {o.name_original or '-'} "
                f"({o.classification}{', ' + ', '.join(o.flags) if o.flags else ''})"
            )
        lines.append(_page_line(page, pages, lang, len(obs), page_size))
        scope()

    elif kind == "confirmed":
        source = "tracked-vessels"
        idents = [i for i in inv.identities.values() if i.status == "CONFIRMED_IDENTIFIER"]
        paged, page, pages = _page(sorted(idents, key=lambda i: i.inventory_id), page, page_size)
        lines.append(
            f"الهويات المؤكدة بمعرّف صالح (دون تعارض): {_num(len(idents))}."
            if ar
            else f"Identities confirmed by a valid identifier (no conflict): {_num(len(idents))}."
        )
        for i in paged:
            lines.append(
                f"- {i.inventory_id}: {_format_id(i, lang)}; "
                f"{'الأسماء' if ar else 'names'}: {', '.join(i.names) or '-'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(sorted(i.datasets))}"
            )
        lines.append(_page_line(page, pages, lang, len(idents), page_size))
        scope()

    elif kind == "name_only":
        source = "ship-sightings"
        obs = [o for o in inv.observations if o.classification == "NAME_ONLY_MENTION"]
        names = sorted({o.name_normalized for o in obs if o.name_normalized})
        paged, page, pages = _page(names, page, page_size)
        lines.append(
            f"أسماء وردت دون أي معرّف يثبت الهوية: {_num(len(names))} اسمًا ({_num(len(obs))} سجلًا). "
            "هذه ليست هويات."
            if ar
            else f"Names mentioned without any identity-establishing identifier: "
            f"{_num(len(names))} names ({_num(len(obs))} records). These are not identities."
        )
        for n in paged:
            ds = sorted({o.dataset for o in obs if o.name_normalized == n})
            lines.append(f"- {inv.name_originals.get(n, n)}: {', '.join(ds)}")
        lines.append(_page_line(page, pages, lang, len(names), page_size))
        scope()

    elif kind == "conflicts":
        source = "tracked-vessels"
        conflicts = [i for i in inv.identities.values() if i.status == "IDENTITY_CONFLICT"]
        ambiguous = {n: v for n, v in inv.name_index.items() if len(v) > 1}
        lines.append(
            f"تعارضات المعرّفات: {_num(len(conflicts))}؛ أسماء تحمل أكثر من هوية: {_num(len(ambiguous))}."
            if ar
            else f"Identifier conflicts: {_num(len(conflicts))}; names shared by several identities: {_num(len(ambiguous))}."
        )
        for i in conflicts:
            lines.append(
                f"- {i.inventory_id}: MMSI {', '.join(sorted(i.mmsi)) or '-'}; "
                f"IMO {', '.join(sorted(i.imo)) or '-'}; "
                f"{'السجلات' if ar else 'records'}: {', '.join(i.observations[:6])}"
            )
        for n, ids in list(ambiguous.items())[:10]:
            lines.append(f"- {n}: {', '.join(sorted(ids))}")
        scope()

    elif kind == "multi_dataset":
        source = "tracked-vessels"
        idents = sorted(
            (i for i in inv.identities.values() if len(i.datasets) > 1),
            key=lambda i: (-len(i.datasets), i.inventory_id),
        )
        paged, page, pages = _page(idents, page, page_size)
        lines.append(
            f"هويات ظهرت في أكثر من مجموعة بيانات: {_num(len(idents))}."
            if ar
            else f"Identities appearing in more than one dataset: {_num(len(idents))}."
        )
        for i in paged:
            lines.append(
                f"- {i.inventory_id}: {', '.join(sorted(i.datasets))} "
                f"({len(i.observations)} {'سجلًا' if ar else 'records'})"
            )
        lines.append(_page_line(page, pages, lang, len(idents), page_size))
        scope()

    elif kind == "evidence":
        source = "tracked-vessels"
        idents = identity_for_value(inv, value or "")
        if not idents:
            lines.append(
                f"لا توجد هوية أو اسم مطابق لـ {value!r}."
                if ar
                else f"No identity or matching name for {value!r}."
            )
            scope()
        else:
            for ident in idents[:3]:
                lines.append(
                    f"الهوية {ident.inventory_id}: {_format_id(ident, lang)}"
                    if ar
                    else f"Identity {ident.inventory_id}: {_format_id(ident, lang)}"
                )
                by_dataset: dict[str, list[Observation]] = defaultdict(list)
                for o in inv.observations:
                    if o.identity_id == ident.inventory_id:
                        by_dataset[o.dataset].append(o)
                for dataset in sorted(by_dataset):
                    group = by_dataset[dataset]
                    lines.append(f"- {dataset}: {len(group)} {'سجلًا' if ar else 'records'}")
                    for o in group[:3]:
                        ev = []
                        if o.mmsi and o.mmsi.valid:
                            ev.append(f"MMSI {o.mmsi.normalized}")
                        if o.imo and o.imo.valid:
                            ev.append(f"IMO {o.imo.normalized}")
                        if o.name_original:
                            ev.append(f"name {o.name_original}")
                        if o.callsign:
                            ev.append(f"callsign {o.callsign}")
                        lines.append(
                            f"  - [{o.record_id}] {o.observed_at or '-'}: " + (", ".join(ev) or "-")
                        )
            scope()

    elif kind == "coverage":
        source = "tracked-vessels"
        lines += [
            "تغطية الجرد:" if ar else "Inventory coverage:",
            f"- {'مجموعات البيانات المفحوصة' if ar else 'Datasets examined'}: {stats['datasets_examined']} "
            f"({', '.join(f'{k}={v}' for k, v in stats['dataset_rows'].items())})",
            f"- {'السجلات المفحوصة' if ar else 'Records examined'}: {_num(stats['records_examined'])}",
            f"- {'صفوف بلا حقول سفن (أحداث الخريطة)' if ar else 'Rows without vessel fields (map events)'}: {_num(stats['rows_without_vessel_fields'])}",
            f"- {'سجلات ذات معلومات سفن' if ar else 'Records with vessel information'}: {_num(len(inv.observations))}",
            f"- {'معرّفات غير صالحة' if ar else 'Invalid identifiers'}: MMSI {stats['mmsi']['invalid']}, IMO {stats['imo']['invalid']}",
            f"- {'أسماء بلا هوية' if ar else 'Name-only names'}: {_num(stats['name_only_rows'])}",
            f"- {'تعارضات' if ar else 'Conflicts'}: {stats['identities']['conflicts']}",
        ]
        if not_ingested:
            lines.append(
                f"- {'غير مُدخلة (لا يمكن جردها)' if ar else 'Not ingested (cannot be inventoried)'}: "
                + ", ".join(not_ingested)
            )
        lines.append(
            "- الاكتمال: كامل بالنسبة للسجلات المُدخلة والمتاحة، وليس بالنسبة للنظام الأصلي."
            if ar
            else "- Completeness: complete for the ingested, accessible records; not for the upstream system."
        )
        scope()

    elif kind == "all_vessels":
        source = "tracked-vessels"
        ident = stats["identities"]
        lines += [
            "لا يوجد رقم واحد للسفن: كل فئة منفصلة."
            if ar
            else "There is no single vessel total: each category is separate.",
            f"- {'السفن المؤكدة بالمعرّف' if ar else 'Confirmed vessels by identifier'}: {_num(ident['confirmed'])}",
            f"- {'تعارضات الهوية (لا تُدمج)' if ar else 'Identity conflicts (never merged)'}: {_num(ident['conflicts'])}",
            f"- {'أسماء تحمل أكثر من هوية' if ar else 'Names with several identities'}: {_num(stats['ambiguous_names'])}",
            f"- {'ذكر بالاسم فقط (ليست هوية)' if ar else 'Name-only mentions (not identity)'}: {_num(stats['name_only_rows'])}",
            f"- {'معرّفات غير صالحة' if ar else 'Invalid identifier observations'}: {_num(stats['invalid_identifier_rows'])}",
            "",
            ("مجموعات البيانات المفحوصة: " if ar else "Datasets examined: ")
            + ", ".join(sorted(inv.datasets_seen)),
            "",
        ]
        idents = sorted(
            (i for i in inv.identities.values() if i.status == "CONFIRMED_IDENTIFIER"),
            key=lambda i: i.inventory_id,
        )
        paged, page, pages = _page(idents, page, page_size)
        lines.append(
            "الهويات المؤكدة (كل هوية معرّف صالح واحد على الأقل):"
            if ar
            else "Confirmed identities (each with at least one valid identifier):"
        )
        for i in paged:
            parts = []
            if i.mmsi:
                parts.append("MMSI " + ", ".join(sorted(i.mmsi)))
            if i.imo:
                parts.append("IMO " + ", ".join(sorted(i.imo)))
            lines.append(
                f"- {i.inventory_id}: {'; '.join(parts) or '-'}; "
                f"{'الأسماء' if ar else 'names'}: {', '.join(i.names) or '-'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(sorted(i.datasets))}"
            )
        lines.append(_page_line(page, pages, lang, len(idents), page_size))
        scope()

    else:  # pragma: no cover - request parsing only emits known kinds
        raise ValueError(f"unknown inventory kind {kind}")

    sql = (
        "SELECT DISTINCT identifiers FROM SSB structured tables "
        f"({', '.join(sorted(inv.datasets_seen))}) WHERE allowed_role_ids contains caller roles"
    )
    if source not in inv.datasets_seen and inv.datasets_seen:
        source = sorted(inv.datasets_seen)[0]
    meta = inv.source_meta.get(source) or next(iter(inv.source_meta.values()), {})
    return InventoryAnswer(
        "\n".join(lines).strip(),
        sql,
        source,
        meta.get("file_name", ""),
        meta.get("version_id", ""),
        meta.get("document_id", ""),
        meta.get("sheet", ""),
    )


# ------------------------------------------------------------------- requests
def parse_request(question: str) -> dict[str, Any] | None:
    """Recognised inventory request (kind + optional value) or None."""
    q = question or ""
    low = q.lower()
    number = re.search(r"\b(\d{7,9})\b", q)
    has_mmsi = bool(re.search(r"\bmmsi\b|إم إم إس آي|ام ام اس اي", q, re.I))
    has_imo = bool(re.search(r"\bimo\b|آي إم أو|ايه ام او", q, re.I))
    named = bool(re.search(r"\b[A-Z][A-Z0-9]+(?:[ .-][A-Z0-9]+)+\b|\b\d{7,9}\b", q))

    def kind(name: str, value: str | None = None) -> dict[str, Any]:
        page = 1
        m = re.search(r"\bpage\s*(\d+)\b|الصفحة\s*(\d+)", q, re.I)
        if m:
            page = int(m.group(1) or m.group(2))
        all_rows = bool(re.search(r"\bshow all\b|\ball\b|الكل|جميع", q, re.I))
        return {"kind": name, "value": value, "page": page, "all": all_rows}

    if re.search(r"conflict|contradict|تعارض|متناقض", low) and re.search(
        r"vessel|identifier|identit|هوية|سفن|أرقام|ارقام", low
    ):
        return kind("conflicts")
    if re.search(
        r"name[- ]only|by name only|mentioned by name|without establishing (its )?identity|"
        r"بالاسم فقط|ورد ذكرها بالاسم|ذكرت بالاسم|دون إثبات هويتها",
        low,
    ):
        return kind("name_only")
    if re.search(
        r"confirmed (vessel )?identit|vessels (with|have) confirmed|"
        r"تأكيد هويت|تم تأكيد هويتها|هويات مؤكدة",
        low,
    ):
        return kind("confirmed")
    if re.search(r"source records|evidence|السجلات المصدرية|الأدلة|الادلة|دليل", low) and re.search(
        r"identit|هوية|supporting|تدعم", low
    ):
        m = re.search(r"(?:for|of|supporting|لـ|عن|المرتبطة بـ?)\s+(.+?)(?:[?.]|$)", q)
        return kind("evidence", (m.group(1) if m else q).strip())
    if re.search(
        r"how complete|completeness|records (were )?examined|inventory coverage|"
        r"مدى اكتمال|اكتمال|عدد السجلات المفحوصة",
        low,
    ):
        return kind("coverage")
    if re.search(
        r"multiple datasets|several datasets|more than one dataset|"
        r"عدة مجموعات بيانات|أكثر من مجموعة",
        low,
    ):
        return kind("multi_dataset")
    if re.search(
        r"datasets? (contain|include|mention|available|about)|which datasets .*(vessel|mmsi|imo)|"
        r"مجموعات البيانات التي تحتوي|ما مجموعات البيانات .*السفينة",
        low,
    ) and (named or re.search(r"this vessel|هذه السفينة|هذا الرقم", low)):
        m = re.search(r"\b(?:about|for)\s+(.+?)(?:[?.]|$)", q) or re.search(
            r"(?:contain(?:s)?|mention(?:s)?|عن|لـ|التي تحتوي على|المرتبطة بـ?)\s+(.+?)(?:[?.]|$)",
            q,
        )
        return kind("vessel_datasets", (m.group(1) if m else q).strip())
    if (
        (has_mmsi or has_imo)
        and re.search(r"\brecords?\b|\brows?\b|\bentries\b|سجلات|صفوف", low)
        and number
    ):
        return kind("records", number.group(1))
    if re.search(
        r"unique vessels|distinct vessels|vessels are represented in the ingested|vessel inventory|"
        r"عدد السفن الفريدة|السفن الفريدة|كم سفينة فريدة",
        low,
    ):
        return kind("counts")
    if re.search(
        r"\ball\b|\bevery\b|\blist\b|\bshow\b|how many (distinct )?(vessel|ship) names|"
        r"اعرض|جميع|كل|كم عدد أسماء السفن",
        low,
    ) and re.search(
        r"vessel names?|ship names?|أسماء السفن|اسماء السفن|list every ship|every ship in|"
        r"all ships in|قائمة السفن",
        low,
    ):
        return kind("names")
    if has_mmsi and re.search(
        r"\bnumbers?\b|\bvalues?\b|\blist\b|\ball\b|أرقام|القيم|جميع|كل", low
    ):
        return kind("mmsi")
    if has_imo and re.search(r"\bnumbers?\b|\bvalues?\b|\blist\b|\ball\b|أرقام|القيم|جميع|كل", low):
        return kind("imo")
    if re.search(
        r"vessels? in the ssb|all vessels|all available (ssb )?(vessels?|ships?)|"
        r"show all.{0,20}(ssb )?(vessels?|ships?)|كل السفن|جميع السفن|السفن في بيانات",
        low,
    ):
        return kind("all_vessels")
    return None


def answer(
    question: str,
    lang: str,
    session: Session,
    roles: list[int],
    storage: LocalStorage,
    *,
    not_ingested: list[str] | None = None,
) -> InventoryAnswer | None:
    """Deterministic inventory answer for a recognised question, else None."""
    request = parse_request(question)
    if request is None:
        return None
    inv = build_inventory(session, roles, storage)
    if not inv.observations and not inv.datasets_seen:
        text = (
            "لا توجد سجلات SSB منظمة متاحة لهذا الدور."
            if lang == "ar"
            else "No SSB structured records are accessible with this role."
        )
        return InventoryAnswer(text, "SSB structured tables: none permitted", "")
    page_size = (
        get_settings().ssb_inventory_max_rows
        if request.get("all")
        else get_settings().ssb_inventory_page_size
    )
    return render(
        inv,
        request,
        lang,
        page=int(request.get("page") or 1),
        page_size=page_size,
        not_ingested=not_ingested,
    )


def export_rows(inv: Inventory, kind: str) -> list[dict[str, Any]]:
    """Flat rows for the CSV/JSON export (identifiers, classification, provenance)."""
    if kind in {"mmsi", "imo"}:
        values = inv.mmsi_values if kind == "mmsi" else inv.imo_values
        rows = inv.mmsi_rows if kind == "mmsi" else inv.imo_rows
        return [
            {
                "value": v,
                "kind": kind,
                "valid": values[v].valid,
                "reason": values[v].reason,
                "observations": rows.get(v, 0),
                "identities": ";".join(
                    sorted({i.inventory_id for i in identity_for_value(inv, v)})
                ),
            }
            for v in sorted(values)
        ]
    if kind == "names":
        return [
            {
                "name_normalized": n,
                "name_original": inv.name_originals.get(n, n),
                "identities": ";".join(sorted(inv.name_index.get(n) or [])),
            }
            for n in sorted(inv.name_index)
        ]
    if kind == "identities":
        return [i.summary() for i in sorted(inv.identities.values(), key=lambda x: x.inventory_id)]
    if kind == "conflicts":
        return [i.summary() for i in inv.identities.values() if i.status == "IDENTITY_CONFLICT"]
    raise ValueError(f"unknown export kind {kind}")


def write_export(inv: Inventory, kind: str, fmt: str, out: Path) -> int:
    """Write the export file (csv or json); returns the row count."""
    rows = export_rows(inv, kind)
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    elif fmt == "csv":
        import csv

        with out.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["value"])
            writer.writeheader()
            writer.writerows(rows)
    else:
        raise ValueError(f"unsupported format {fmt}")
    return len(rows)
