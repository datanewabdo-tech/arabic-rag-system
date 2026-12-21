"""WS1C/WS1D: structured intelligence core for the SSB lane.

Foundation services used by every structured handler:

* :class:`IdentityEngine` - canonical vessel identities (merge only on a valid
  shared MMSI/IMO), confirmed vs possible matches, conflicts and one definition
  per count;
* :class:`CoverageEngine` - what is ingested, what is not, and what a zero means;
* :class:`EvidenceRecord` - source table, records examined, filters, method and
  snapshot for every answer;
* :class:`Plan` - a validated, versioned plan of whitelisted operations. The
  LLM may only produce a plan; it never computes an answer or writes SQL;
* :func:`execute` - one deterministic executor per operation over the loaded
  SSB tables (role filtering happened when the tables were loaded);
* :func:`render` - bilingual template answers with values inserted by code.

There is no free-form SQL in this module and no plan field can carry roles or
permissions: the executor only ever sees the rows the caller may access.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.ssb import structured as S

# --------------------------------------------------------------------------- plan
OPS = (
    "identity_lookup",
    "identity_conflicts",
    "mmsi_without_imo",
    "vessel_metrics",
    "gaps_threshold",
    "longest_gap",
    "fixes_per_period",
    "activity_in_window",
    "vessels_by_day",
    "rank_vessels",
    "event_counts",
    "compare",
    "proximity",
    "category_inventory",
    "availability",
    "record_lookup",
)
#: Keys a plan step may never carry: authorization is the executor's job.
FORBIDDEN_KEYS = {"roles", "role_ids", "permissions", "sql", "allowed_role_ids", "user"}
MAX_PLAN_STEPS = 4

PlanStatus = Literal["supported", "needs_clarification", "unsupported"]


@dataclass
class PlanStep:
    op: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class Plan:
    steps: list[PlanStep]
    status: PlanStatus = "supported"
    reason: str = ""
    output_form: str = "answer"
    lang: str = ""
    version: int = 1

    def ops(self) -> list[str]:
        return [s.op for s in self.steps]

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "status": self.status,
            "reason": self.reason,
            "output_form": self.output_form,
            "lang": self.lang,
            "steps": [{"op": s.op, "params": s.params} for s in self.steps],
        }


class PlanRejected(ValueError):
    """A plan is malformed, unsupported, or tries to carry authorization."""


def validate_plan(raw: Any) -> Plan:
    """Strict validation of a plan (from the LLM or the fast path)."""
    if not isinstance(raw, dict):
        raise PlanRejected("plan must be an object")
    allowed_top = {"version", "status", "reason", "output_form", "lang", "steps"}
    extra = set(raw) - allowed_top
    if extra:
        raise PlanRejected(f"unknown plan fields: {sorted(extra)}")
    status = raw.get("status", "supported")
    if status not in ("supported", "needs_clarification", "unsupported"):
        raise PlanRejected(f"bad status {status!r}")
    steps_raw = raw.get("steps") or []
    if not isinstance(steps_raw, list) or len(steps_raw) > MAX_PLAN_STEPS:
        raise PlanRejected("steps must be a list of at most 4 steps")
    steps: list[PlanStep] = []
    for step in steps_raw:
        if not isinstance(step, dict):
            raise PlanRejected("each step must be an object")
        extra = set(step) - {"op", "params"}
        if extra:
            raise PlanRejected(f"unknown step fields: {sorted(extra)}")
        op = step.get("op")
        if op not in OPS:
            raise PlanRejected(f"unknown operation {op!r}")
        params = step.get("params") or {}
        if not isinstance(params, dict) or set(params) & FORBIDDEN_KEYS:
            raise PlanRejected("params must be an object without authorization keys")
        steps.append(PlanStep(op=str(op), params=params))
    if status == "supported" and not steps:
        raise PlanRejected("a supported plan needs at least one step")
    return Plan(
        steps=steps,
        status=status,
        reason=str(raw.get("reason", "")),
        output_form=str(raw.get("output_form", "answer")),
        lang=str(raw.get("lang", "")),
        version=int(raw.get("version", 1)),
    )


# ------------------------------------------------------------------------ evidence
@dataclass
class EvidenceRecord:
    source_table: str
    record_ids: list[str] = field(default_factory=list)
    records_examined: int = 0
    filters: list[str] = field(default_factory=list)
    method: str = ""
    snapshot: str = ""
    dataset_version: str = ""

    def render(self, lang: str = "en") -> str:
        parts = [
            f"{self.source_table}: {self.records_examined} records examined"
            + (f" ({len(self.record_ids)} referenced)" if self.record_ids else "")
        ]
        if self.filters:
            parts.append(("filters: " if lang != "ar" else "المرشحات: ") + "; ".join(self.filters))
        if self.method:
            parts.append(("method: " if lang != "ar" else "الطريقة: ") + self.method)
        if self.snapshot:
            parts.append(("data as of " if lang != "ar" else "البيانات حتى ") + self.snapshot)
        return " | ".join(parts)


# ------------------------------------------------------------------------ identity
@dataclass
class Identity:
    key: str
    mmsi: set[str] = field(default_factory=set)
    imo: set[str] = field(default_factory=set)
    names: set[str] = field(default_factory=set)

    @property
    def confirmed(self) -> bool:
        return bool(self.mmsi or self.imo)


def _norm_name(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _valid_mmsi(value: Any) -> str | None:
    from app.ssb.inventory import normalize_mmsi

    ident = normalize_mmsi(value)
    return ident.normalized if ident is not None and ident.valid else None


def _valid_imo(value: Any) -> str | None:
    from app.ssb.inventory import normalize_imo

    ident = normalize_imo(value)
    return ident.normalized if ident is not None and ident.valid else None


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


class IdentityEngine:
    """One identity definition for every SSB handler.

    Union-find over (name, MMSI, IMO) observations. Two observations merge only
    when they share a *valid* MMSI or IMO (check digit included). A name never
    merges identities: a name shared by two identities stays ambiguous.
    """

    def __init__(self, observations: list[tuple[str | None, Any, Any]]) -> None:
        parent: list[int] = list(range(len(observations)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i: int, j: int) -> None:
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[rj] = ri

        first: dict[tuple[str, str], int] = {}
        for i, (_name, mmsi, imo) in enumerate(observations):
            for kind, value in (("mmsi", _valid_mmsi(mmsi)), ("imo", _valid_imo(imo))):
                if value is None:
                    continue
                key = (kind, value)
                if key in first:
                    union(first[key], i)
                else:
                    first[key] = i
        groups: dict[int, Identity] = {}
        for i, (name, mmsi, imo) in enumerate(observations):
            root = find(i)
            ident = groups.setdefault(root, Identity(key=f"id:{root}"))
            if _valid_mmsi(mmsi):
                ident.mmsi.add(_valid_mmsi(mmsi) or "")
            if _valid_imo(imo):
                ident.imo.add(_valid_imo(imo) or "")
            if _norm_name(name):
                ident.names.add(_norm_name(name))
        self.identities = sorted(groups.values(), key=lambda x: (sorted(x.mmsi), sorted(x.imo), sorted(x.names)))
        self.by_mmsi: dict[str, Identity] = {}
        self.by_imo: dict[str, Identity] = {}
        self.by_name: dict[str, list[Identity]] = defaultdict(list)
        for ident in self.identities:
            for m in ident.mmsi:
                self.by_mmsi[m] = ident
            for i in ident.imo:
                self.by_imo[i] = ident
            for n in ident.names:
                if ident not in self.by_name[n]:
                    self.by_name[n].append(ident)

    def resolve(self, text: str) -> tuple[list[Identity], str]:
        """(identities, how) for a vessel mentioned by MMSI, IMO or name."""
        for token in re.findall(r"\b\d{9}\b", text):
            if token in self.by_mmsi:
                return [self.by_mmsi[token]], f"mmsi {token}"
        for token in re.findall(r"\b\d{7}\b", text):
            if token in self.by_imo:
                return [self.by_imo[token]], f"imo {token}"
        names = sorted(self.by_name, key=len, reverse=True)
        for name in names:
            if name and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text.casefold()):
                return list(self.by_name[name]), f"name {name}"
        return [], ""

    def conflicts(self) -> dict[str, Any]:
        imo_mmsi: dict[str, set[str]] = defaultdict(set)
        mmsi_imo: dict[str, set[str]] = defaultdict(set)
        name_mmsi: dict[str, set[str]] = defaultdict(set)
        for ident in self.identities:
            for imo in ident.imo:
                imo_mmsi[imo] |= ident.mmsi
            for mmsi in ident.mmsi:
                mmsi_imo[mmsi] |= ident.imo
            for name in ident.names:
                name_mmsi[name] |= ident.mmsi
        return {
            "imo_with_multiple_mmsi": {k: sorted(v) for k, v in imo_mmsi.items() if len(v) > 1},
            "mmsi_with_multiple_imo": {k: sorted(v) for k, v in mmsi_imo.items() if len(v) > 1},
            "name_with_multiple_mmsi": {k: sorted(v) for k, v in name_mmsi.items() if len(v) > 1},
        }

    def counts(self, fixes_mmsi: set[str], tracked_records: int) -> dict[str, int]:
        """One definition per count; every answer must state which it reports."""
        conflicts = self.conflicts()
        return {
            "confirmed_identities": sum(1 for i in self.identities if i.confirmed),
            "unique_valid_mmsi": len(self.by_mmsi),
            "unique_valid_imo": len(self.by_imo),
            "tracked_vessel_records": tracked_records,
            "vessels_with_ais_fixes": len(fixes_mmsi),
            "name_only_mentions": sum(1 for n, ids in self.by_name.items() if not any(i.confirmed for i in ids)),
            "ambiguous_names": sum(1 for ids in self.by_name.values() if len(ids) > 1),
            "identity_conflicts": sum(len(v) for v in conflicts.values()),
        }


# ------------------------------------------------------------------------ coverage
class CoverageEngine:
    """What data exists, what was ingested, and what a zero means."""

    _LIVE_KEYS = {
        "fixes": "ais_fixes",
        "vessels": "vessels/",
        "events": "vessel_events/",
        "sightings": "ship_sightings/",
        "ais_contacts": "ais_contacts/",
        "area_contacts": "area_contacts/",
        "screening": "screening_alert_state/",
        "map_events": "map_events/",
    }

    def __init__(self, tables: dict[str, dict[str, Any]], catalog: dict[str, Any] | None = None) -> None:
        self.tables = tables
        if catalog is None:
            path = _catalog_path()
            catalog = json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else {}
        self.catalog = {e["dataset_id"]: e for e in catalog.get("datasets", [])}
        self.generated_at = catalog.get("generated_at", "")
        self.rows = {name: len((t or {}).get("rows") or []) for name, t in tables.items()}

    def _entry(self, dataset: str) -> dict[str, Any]:
        if dataset in self.catalog:
            return self.catalog[dataset]
        stem = dataset.rstrip("/").split("/")[-1]
        for entry in self.catalog.values():
            source = str(entry.get("source_file", ""))
            if source == dataset or source.split("/")[-1].startswith(stem):
                return entry
        return {}

    def status(self, dataset: str) -> str:
        entry = self._entry(dataset)
        if entry and entry.get("ingestion_status") == "not_ingested":
            return "not_ingested"
        if entry and entry.get("ingestion_status") in ("ingested", "partially_ingested"):
            return str(entry["ingestion_status"])
        return "not_ingested"

    def available_count(self, dataset: str) -> int | None:
        entry = self._entry(dataset)
        return int(entry["available_count"]) if entry and entry.get("available_count") is not None else None

    def inventory(self) -> list[dict[str, Any]]:
        out = []
        for name, rows in self.rows.items():
            ds = self._LIVE_KEYS.get(name, name)
            out.append({"dataset": ds, "status": "ingested", "records": rows})
        for ds, entry in sorted(self.catalog.items()):
            if entry.get("ingestion_status") == "not_ingested":
                out.append({"dataset": ds, "status": "not_ingested", "available": entry.get("available_count")})
        return out

    def not_ingested(self) -> list[tuple[str, int | None]]:
        return [
            (ds, e.get("available_count"))
            for ds, e in sorted(self.catalog.items())
            if e.get("ingestion_status") == "not_ingested"
        ]

    def note(self, lang: str = "en", dataset: str | None = None) -> str:
        if dataset:
            entry = self._entry(dataset)
            name = entry.get("dataset_name_ar" if lang == "ar" else "dataset_name_en", dataset)
            if self.status(dataset) == "not_ingested":
                n = entry.get("available_count")
                return (
                    f"{name}: غير مُدرجة في هذا النظام"
                    + (f" ({n} سجلًا متاحًا في العينة)" if n is not None else "")
                    if lang == "ar"
                    else f"{name}: not ingested in this system"
                    + (f" ({n} records in the sample)" if n is not None else "")
                )
            return (
                f"{name}: {self.status(dataset)}"
                if lang != "ar"
                else f"{name}: {self.status(dataset)}"
            )
        live = ", ".join(f"{k} {v}" for k, v in sorted(self.rows.items()))
        return (
            f"Coverage: ingested tables - {live}. Un-ingested categories are listed on request."
            if lang != "ar"
            else f"التغطية: الجداول المُدرجة - {live}. تُذكر الفئات غير المُدرجة عند الطلب."
        )


def _catalog_path() -> Any:
    from pathlib import Path

    return Path(__file__).resolve().parent / "dataset_catalog.json"


def snapshot_label(tables: dict[str, dict[str, Any]]) -> str:
    """Dataset snapshot label: file name + version prefix of the fixes source."""
    fx = tables.get("fixes") or {}
    if fx.get("version_id"):
        return f"{fx.get('file_name', 'fixes')} version {str(fx['version_id'])[:8]}"
    return ""


# --------------------------------------------------------------------------- data
@dataclass
class SsbData:
    tables: dict[str, dict[str, Any]]
    fixes: list[S.Fix]
    vessels: list[S.Vessel]
    identity: IdentityEngine
    coverage: CoverageEngine
    snapshot: str

    @property
    def fixes_by_mmsi(self) -> dict[str, list[S.Fix]]:
        out: dict[str, list[S.Fix]] = defaultdict(list)
        for f in self.fixes:
            out[f.mmsi].append(f)
        return out

    def gaps(self, fixes: list[S.Fix]) -> list[tuple[float, datetime, datetime]]:
        return [
            ((b.at - a.at).total_seconds() / 3600.0, a.at, b.at)
            for a, b in zip(fixes, fixes[1:], strict=False)
        ]


def load(tables: dict[str, dict[str, Any]]) -> SsbData:
    """Build the core data structures from role-filtered SSB tables."""
    from app.ssb.query import _vessels

    fixes = S.parse_fixes((tables.get("fixes") or {}).get("rows") or [])
    vessels = _vessels(tables)
    observations: list[tuple[str | None, Any, Any]] = []
    for r in (tables.get("vessels") or {}).get("rows") or []:
        observations.append((r.get("name"), r.get("mmsi"), r.get("imo")))
    for key, name_col in (("area_contacts", "name"), ("ais_contacts", "name"), ("sightings", "ship")):
        for r in (tables.get(key) or {}).get("rows") or []:
            observations.append((r.get(name_col), r.get("mmsi"), r.get("imo")))
    for f in fixes:
        observations.append((None, f.mmsi, None))
    for r in (tables.get("events") or {}).get("rows") or []:
        mmsi = str(r.get("vessel_key") or "").split(":")[-1]
        observations.append((None, mmsi, None))
    return SsbData(
        tables=tables,
        fixes=fixes,
        vessels=vessels,
        identity=IdentityEngine(observations),
        coverage=CoverageEngine(tables),
        snapshot=snapshot_label(tables),
    )


# ---------------------------------------------------------------------- executors
@dataclass
class ExecResult:
    facts: list[str]
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    evidence: EvidenceRecord | None = None
    coverage: str = ""
    not_found: bool = False
    definitions: list[str] = field(default_factory=list)


def _fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    if isinstance(value, float):
        return f"{value:,.3f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _vessel_label(ident: Identity, data: SsbData) -> str:
    name = ""
    for n in sorted(ident.names):
        name = n
        break
    real = next((v.name for v in data.vessels if v.mmsi in ident.mmsi and v.name), "")
    if real:
        name = real
    mmsi = ", ".join(sorted(ident.mmsi)) or "-"
    imo = ", ".join(sorted(ident.imo)) or "-"
    return f"{name or 'Unknown'} (MMSI {mmsi}; IMO {imo})"


def _metrics(fixes: list[S.Fix]) -> dict[str, Any]:
    gaps = [
        ((b.at - a.at).total_seconds() / 3600.0, a.at, b.at)
        for a, b in zip(fixes, fixes[1:], strict=False)
    ]
    longest = max(gaps, default=(0.0, None, None), key=lambda g: g[0])
    speeds = [f.sog for f in fixes if f.sog is not None]
    path = sum(
        S.haversine_km(a.lat, a.lon, b.lat, b.lon)
        for a, b in zip(fixes, fixes[1:], strict=False)
    )
    return {
        "fix_count": len(fixes),
        "first": fixes[0].at if fixes else None,
        "last": fixes[-1].at if fixes else None,
        "days": len({f.at.date() for f in fixes}),
        "max_gap_h": longest[0],
        "max_gap_start": longest[1],
        "max_gap_end": longest[2],
        "gaps_gt6": sum(1 for g in gaps if g[0] > 6),
        "gaps_gt24": sum(1 for g in gaps if g[0] > 24),
        "mean_speed": (sum(speeds) / len(speeds)) if speeds else None,
        "max_speed": max(speeds) if speeds else None,
        "path_length_km": path,
    }


def _window(data: SsbData, params: dict[str, Any]) -> tuple[datetime, datetime, str]:
    if params.get("start") and params.get("end"):
        start = datetime.fromisoformat(str(params["start"])).replace(tzinfo=UTC)
        end = datetime.fromisoformat(str(params["end"])).replace(tzinfo=UTC)
        if len(str(params["end"])) == 10:
            # A date-only end is inclusive: the whole end day belongs to the window.
            end += timedelta(days=1)
        return start, end, "absolute"
    days = int(params.get("days") or 7)
    anchor = data.fixes[-1].at if data.fixes else datetime.now(UTC)
    return anchor - timedelta(days=days), anchor, f"relative to the dataset's last fix ({anchor.isoformat()})"


def execute(plan: Plan, data: SsbData) -> ExecResult:
    """Run a validated plan over role-filtered data (no plan can bypass roles)."""
    step = plan.steps[0]
    op, p = step.op, step.params
    ev = EvidenceRecord(source_table="", snapshot=data.snapshot)
    if op == "identity_lookup":
        ids, how = data.identity.resolve(str(p.get("vessel", "")))
        if not ids:
            return ExecResult([], not_found=True, coverage=data.coverage.note())
        facts = [f"{_vessel_label(i, data)}." for i in ids]
        if len(ids) > 1:
            facts.insert(0, f"Ambiguous: {len(ids)} identities match ({how}).")
        ev.source_table, ev.records_examined = "tracked-vessels/area-contacts/ais-contacts", len(ids)
        return ExecResult(facts, evidence=ev, coverage=data.coverage.note())

    if op == "identity_conflicts":
        c = data.identity.conflicts()
        facts = [
            f"{len(c['imo_with_multiple_mmsi'])} IMO values map to more than one MMSI.",
            f"{len(c['mmsi_with_multiple_imo'])} MMSI values map to more than one IMO.",
            f"{len(c['name_with_multiple_mmsi'])} names map to more than one MMSI.",
        ]
        rows = [[imo, ", ".join(v)] for imo, v in list(c["imo_with_multiple_mmsi"].items())[:20]]
        ev.source_table, ev.records_examined = "all identity tables", len(data.identity.identities)
        return ExecResult(
            facts,
            ["imo", "mmsi values"],
            rows,
            ev,
            data.coverage.note(),
            definitions=["conflicts are kept as conflicts and never merged"],
        )

    if op == "mmsi_without_imo":
        out = []
        for m, fixes in sorted(data.fixes_by_mmsi.items()):
            ident = data.identity.by_mmsi.get(m)
            if ident is None or not ident.imo:
                out.append((m, fixes[0].vessel_key if fixes else ""))
        for ident in data.identity.identities:
            for m in ident.mmsi:
                if not ident.imo and m not in {x[0] for x in out}:
                    out.append((m, ", ".join(sorted(ident.names))))
        ev.source_table, ev.records_examined = "fixes + identity tables", sum(len(v) for v in data.fixes_by_mmsi.values())
        facts = [f"{len(out)} distinct MMSI have no valid IMO."]
        return ExecResult(
            facts,
            ["mmsi", "name/vessel key"],
            [[m, n] for m, n in out[:20]],
            ev,
            data.coverage.note(),
            definitions=["distinct MMSI values seen anywhere, with no valid IMO (check digit validated)"],
        )

    if op in ("vessel_metrics", "longest_gap", "compare"):
        text = " ".join(str(p.get(k, "")) for k in ("vessel", "vessel_a", "vessel_b"))
        ids, _ = data.identity.resolve(text)
        if op == "compare" and len(ids) >= 2:
            pairs = ids[:2]
        elif ids:
            pairs = ids[:1]
        else:
            return ExecResult([], not_found=True, coverage=data.coverage.note())
        facts: list[str] = []
        rows: list[list[Any]] = []
        for ident in pairs:
            mmsi = sorted(ident.mmsi)[0] if ident.mmsi else ""
            m = _metrics(data.fixes_by_mmsi.get(mmsi, []))
            label = _vessel_label(ident, data)
            if op == "longest_gap":
                facts.append(f"Longest AIS gap for {label}: {m['max_gap_h']:.2f} h.")
            else:
                facts.append(
                    f"{label}: {m['fix_count']:,} AIS fixes; first {_fmt(m['first'])}; last {_fmt(m['last'])}; "
                    f"longest gap {m['max_gap_h']:.2f} h; {m['gaps_gt6']} gaps over 6 h; {m['gaps_gt24']} over 24 h."
                )
            rows.append(
                [
                    label,
                    m["fix_count"],
                    _fmt(m["first"]),
                    _fmt(m["last"]),
                    m["days"],
                    round(m["max_gap_h"], 2),
                    m["gaps_gt6"],
                    m["gaps_gt24"],
                    round(m["path_length_km"], 1),
                ]
            )
        ev.source_table, ev.records_examined = "fixes", len(data.fixes)
        ev.method = "consecutive stored fixes sorted by UTC time; gaps are differences, no interpolation"
        return ExecResult(
            facts,
            ["vessel", "fixes", "first", "last", "days", "max gap h", "gaps>6h", "gaps>24h", "track km"],
            rows,
            ev,
            data.coverage.note(),
        )

    if op == "gaps_threshold":
        threshold = float(p.get("hours") or 24)
        facts_rows = []
        for m, fixes in sorted(data.fixes_by_mmsi.items()):
            m_gaps = [
                ((b.at - a.at).total_seconds() / 3600.0, a.at, b.at)
                for a, b in zip(fixes, fixes[1:], strict=False)
            ]
            big = [g for g in m_gaps if g[0] > threshold]
            if big:
                facts_rows.append([m, len(big), round(max(g[0] for g in big), 2), _fmt(big[0][1]), _fmt(big[0][2])])
        facts_rows.sort(key=lambda r: -r[2])
        ev.source_table, ev.records_examined = "fixes", len(data.fixes)
        ev.method = f"gaps computed from consecutive fixes (> {threshold:g} h), never from alert text"
        return ExecResult(
            [f"{len(facts_rows)} vessels have at least one AIS gap longer than {threshold:g} h."],
            ["mmsi", "gaps", "longest h", "first gap start", "first gap end"],
            facts_rows[:20],
            ev,
            data.coverage.note(),
        )

    if op == "fixes_per_period":
        month = str(p.get("month") or "")
        counts: Counter[str] = Counter(
            f.at.date().isoformat() for f in data.fixes if not month or f.at.date().isoformat().startswith(month)
        )
        rows = sorted(counts.items())
        ev.source_table, ev.records_examined = "fixes", len(data.fixes)
        return ExecResult(
            [f"{len(rows)} days with recorded fixes" + (f" in {month}" if month else "") + "."],
            ["date (UTC)", "fixes"],
            rows,
            ev,
            data.coverage.note(),
        )

    if op == "activity_in_window":
        start, end, how = _window(data, p)
        in_window = [f for f in data.fixes if start <= f.at <= end]
        per_vessel = Counter(f.vessel_key for f in in_window)
        ev.source_table, ev.records_examined = "fixes", len(data.fixes)
        ev.filters = [f"{start.isoformat()} <= at <= {end.isoformat()} ({how})"]
        return ExecResult(
            [f"{len(in_window):,} AIS fixes from {len(per_vessel)} vessels between {_fmt(start)} and {_fmt(end)}."],
            ["vessel", "fixes"],
            [[k, v] for k, v in per_vessel.most_common(20)],
            ev,
            data.coverage.note(),
        )

    if op == "vessels_by_day":
        day = str(p.get("date") or "")
        counts = Counter(f.vessel_key for f in data.fixes if f.at.date().isoformat() == day)
        ev.source_table, ev.records_examined = "fixes", len(data.fixes)
        ev.filters = [f"date = {day} (UTC)"]
        return ExecResult(
            [f"{len(counts)} vessels transmitted AIS on {day} (UTC)."] if day else ["No date was given."],
            ["vessel", "fixes"],
            [[k, v] for k, v in counts.most_common()],
            ev,
            data.coverage.note(),
        )

    if op == "rank_vessels":
        by = str(p.get("by") or "fixes")
        if by == "events":
            counts = Counter(str(r.get("vessel_key")) for r in (data.tables.get("events") or {}).get("rows") or [])
            ev.source_table = "vessel-events"
            values = counts
        elif by == "max_gap":
            values = Counter(
                {m: round(_metrics(fx)["max_gap_h"], 2) for m, fx in data.fixes_by_mmsi.items()}
            )
            ev.source_table = "fixes"
        else:
            values = Counter(f.vessel_key for f in data.fixes)
            ev.source_table = "fixes"
        limit = int(p.get("limit") or 10)
        rows = [[k, v] for k, v in values.most_common(limit)]
        ev.records_examined = sum(values.values())
        return ExecResult(
            [f"Top {len(rows)} vessels by {by}."],
            ["vessel", by],
            rows,
            ev,
            data.coverage.note(),
        )

    if op == "event_counts":
        events = (data.tables.get("events") or {}).get("rows") or []
        mmsis: set[str] = set()
        if p.get("vessel"):
            ids, _ = data.identity.resolve(str(p["vessel"]))
            mmsis = {m for i in ids for m in i.mmsi}
        if mmsis:  # an unresolved mention never filters the count
            rows = [r for r in events if str(r.get("vessel_key")).split(":")[-1] in mmsis]
            counts = Counter(str(r.get("kind")) for r in rows)
            ev.filters = [f"vessel {sorted(mmsis)}"]
        else:
            counts = Counter(str(r.get("kind")) for r in events)
        ev.source_table, ev.records_examined = "vessel-events", len(events)
        return ExecResult(
            [f"{len(counts)} event types; {sum(counts.values())} events."],
            ["event kind", "events"],
            [[k, v] for k, v in counts.most_common(20)],
            ev,
            data.coverage.note(),
        )

    if op == "proximity":
        delta = float(p.get("delta_minutes") or 30)
        window = [f for f in data.fixes]
        best: dict[tuple[str, str], tuple[float, str]] = {}
        j = 0
        for i, a in enumerate(window):
            if j < i:
                j = i
            while j < len(window) and (window[j].at - a.at).total_seconds() <= delta * 60:
                b = window[j]
                j += 1
                if a.vessel_key == b.vessel_key:
                    continue
                km = S.haversine_km(a.lat, a.lon, b.lat, b.lon)
                key = tuple(sorted((a.vessel_key, b.vessel_key)))
                if key not in best or km < best[key][0]:
                    best[key] = (km, a.at.isoformat())
        ranked = sorted(((k[0], k[1], v[0], v[1]) for k, v in best.items()), key=lambda x: x[2])
        ev.source_table, ev.records_examined = "fixes", len(data.fixes)
        ev.method = (
            f"recorded fixes only, haversine, time tolerance {delta:g} min, one record per vessel pair "
            "(closest observation), no interpolation"
        )
        return ExecResult(
            [f"Closest recorded vessel pair: {ranked[0][2]:.1f} km."] if ranked else ["No pairs."],
            ["vessel a", "vessel b", "km", "at"],
            [[a, b, round(km, 1), at] for a, b, km, at in ranked[:10]],
            ev,
            data.coverage.note(),
        )

    if op == "category_inventory":
        inv = data.coverage.inventory()
        rows = [[x["dataset"], x["status"], x.get("records", x.get("available"))] for x in inv]
        ev.source_table = "dataset catalogue + document registry"
        return ExecResult(
            ["Ingested and not-ingested SSB categories are listed separately."],
            ["category", "status", "records"],
            rows,
            ev,
            data.coverage.note(),
            definitions=[
                "'records' counts records ingested in this system; 'available' is the sample size; "
                "not-ingested categories are never shown as zero"
            ],
        )

    if op == "availability":
        ds = str(p.get("dataset") or "")
        ev.source_table = "dataset catalogue"
        return ExecResult(
            [data.coverage.note(str(p.get("lang") or "en"), ds)],
            not_found=False,
            coverage=data.coverage.note(),
        )

    if op == "record_lookup":
        kind = str(p.get("record_type") or "")
        text = str(p.get("text") or "")
        record_id = str(p.get("record_id") or "")
        table_key = {
            "vessel_event": "events",
            "area_contact": "area_contacts",
            "military_ais_contact": "ais_contacts",
            "ship_sighting": "sightings",
        }.get(kind)
        if not table_key:
            return ExecResult([], not_found=True)
        rows = (data.tables.get(table_key) or {}).get("rows") or []
        row = None
        if record_id:
            row = next((r for r in rows if str(r.get("id")) == record_id), None)
        if row is None:
            mmsi = re.findall(r"\b\d{9}\b", text)
            name = re.search(r"for ([A-Z][\w .&-]{2,}?)(?:\(|$|\?)", text)
            for r in rows:
                if mmsi and str(r.get("mmsi")) == mmsi[0]:
                    row = r
                    break
                if name and str(r.get("name") or r.get("ship") or "").casefold() == name.group(1).strip().casefold():
                    row = r
                    break
        if row is None:
            return ExecResult([], not_found=True, coverage=data.coverage.note())
        fields = [
            (k, v)
            for k, v in row.items()
            if k not in ("is_total_row",) and v not in (None, "")
        ]
        facts = [f"{kind} {row.get('id')}: " + "; ".join(f"{k}={_fmt(v)}" for k, v in fields[:8])]
        ev.source_table = table_key
        ev.record_ids = [str(row.get("id"))]
        ev.records_examined = len(rows)
        return ExecResult(facts, ["field", "value"], [[k, v] for k, v in fields], ev, data.coverage.note())

    return ExecResult([], not_found=True)


# ------------------------------------------------------------------------- render
def render(plan: Plan, result: ExecResult, lang: str = "en") -> str:
    """Bilingual template answer: values are inserted by code, never by the LLM."""
    ar = lang == "ar"
    lines: list[str] = []
    if result.not_found:
        return (
            "لم أجد هذه المعلومة في البيانات المهيكلة المتاحة."
            if ar
            else "I could not find this in the available structured data."
        )
    long = "\n".join(result.facts) if result.facts else ""
    if long:
        lines.append(long)
    if result.rows and result.columns:
        if len(lines) < 45:
            header = " | ".join(str(c) for c in result.columns)
            table = [header] + [" | ".join(_fmt(c) for c in row) for row in result.rows[:20]]
            lines.append("\n".join(table))
            if len(result.rows) > 20:
                lines.append(
                    (f"... ({len(result.rows)} صفًا؛ اطلب المزيد لعرضها)" if ar else f"... ({len(result.rows)} rows; ask for more)")
                )
    if result.definitions:
        lines.append(("التعريفات: " if ar else "Definitions: ") + "; ".join(result.definitions))
    interpreted = _interpreted(plan, ar)
    if interpreted:
        lines.append(interpreted)
    if result.coverage:
        lines.append(result.coverage)
    if result.evidence:
        lines.append(result.evidence.render(lang))
    return "\n\n".join(x for x in lines if x)


def _interpreted(plan: Plan, ar: bool) -> str:
    if not plan.steps:
        return ""
    op = plan.steps[0].op
    labels = {
        "identity_lookup": ("البحث عن هوية سفينة", "vessel identity lookup"),
        "identity_conflicts": ("تعارضات الهوية", "identity conflicts"),
        "mmsi_without_imo": ("أرقام MMSI بدون رقم IMO صالح", "MMSI values without a valid IMO"),
        "vessel_metrics": ("مقاييس سفينة من تثبيتات AIS", "per-vessel AIS metrics"),
        "gaps_threshold": ("فجوات AIS تتجاوز حدًا، محسوبة من التثبيتات", "AIS gaps over a threshold, from fixes"),
        "longest_gap": ("أطول فجوة AIS", "longest AIS gap"),
        "fixes_per_period": ("تثبيتات لكل فترة", "fixes per period"),
        "activity_in_window": ("النشاط ضمن نطاق زمني", "activity in a time window"),
        "vessels_by_day": ("السفن النشطة في يوم", "vessels active on a day"),
        "rank_vessels": ("ترتيب السفن", "vessel ranking"),
        "event_counts": ("عدد الأحداث", "event counts"),
        "compare": ("مقارنة سفينتين", "two-vessel comparison"),
        "proximity": ("أقرب السفن من بعضها بتثبيتات مسجلة", "closest recorded vessels"),
        "category_inventory": ("جرد فئات SSB", "SSB category inventory"),
        "availability": ("توفر مجموعة بيانات", "dataset availability"),
        "record_lookup": ("البحث عن سجل محدد", "specific record lookup"),
    }
    ar_label, en_label = labels.get(op, (op, op))
    return ("فُسّر السؤال على أنه: " + ar_label) if ar else ("Interpreted as: " + en_label)
