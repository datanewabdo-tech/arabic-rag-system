"""Bounded planner: deterministic decomposition, typed tools, trace, limits.

The planner is a small state machine inside the FastAPI process - no agent
framework. It selects at most ``MAX_TOOL_CALLS`` registered tools, validates
every argument against the tool's Pydantic schema, executes read-only tools with
a per-tool limit, and records a request-scoped trace. The LLM is only used for
the final explanation elsewhere in the pipeline; it never chooses an
unregistered tool or writes executable code/SQL here.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.evidence.model import Coverage, EvidenceLedger, FactType, Provenance
from app.planning.registry import TOOLS

MAX_TOOL_CALLS = 6
MAX_LLM_CALLS = 2


@dataclass
class ToolContext:
    """Everything a tool may read: no network, no writes."""

    session: Session
    storage: Any
    roles: list[int]
    settings: Settings
    retriever: Any = None
    lang: str = "en"


@dataclass
class ToolResult:
    """Typed result of one tool call."""

    tool: str
    ok: bool
    text: str = ""
    value: Any = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    coverage: Coverage | None = None
    error: str = ""
    seconds: float = 0.0


@dataclass
class ToolCall:
    """One requested tool invocation before validation."""

    tool: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class PlanStep:
    """One executed (or rejected) tool call in the trace."""

    tool: str
    args: dict[str, Any]
    ok: bool
    error: str = ""
    seconds: float = 0.0
    output_kind: str = ""
    evidence_count: int = 0


@dataclass
class PlanTrace:
    """Request-scoped trace of the bounded planner."""

    question: str
    language: str
    intent: str
    steps: list[PlanStep] = field(default_factory=list)
    total_s: float = 0.0
    answer_state: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "language": self.language,
            "intent": self.intent,
            "tool_calls": len(self.steps),
            "steps": [vars(s) if hasattr(s, "__dict__") else s for s in self.steps],
            "answer_state": self.answer_state,
            "total_s": round(self.total_s, 3),
        }


# --------------------------------------------------------------------------- plan
_ID = re.compile(r"\b\d{7,9}\b")


def _identifier(question: str) -> str:
    m = _ID.search(question)
    return m.group(0) if m else ""


def make_plan(question: str, lang: str = "en") -> list[ToolCall]:
    """Deterministic decomposition into registered tools (bounded)."""
    q = (question or "").lower()
    calls: list[ToolCall] = []
    ident = _identifier(question)

    def add(tool: str, args: dict[str, Any] | None = None) -> None:
        if any(c.tool == tool for c in calls):
            return
        calls.append(ToolCall(tool, args or {}))

    if re.search(r"conflict|ambiguous|تعارض|غامض|مكرر", q):
        add("identity_conflicts")
    if re.search(r"proximity|near each other|nearby|بالقرب من بعض|قرب بعضها|متقاربة", q):
        from app.ssb.query import _proximity_params

        parsed = _proximity_params(question)
        add(
            "nearby_vessels",
            {
                "hours": parsed["window_hours"],
                "minutes": parsed["delta_minutes"],
                "radius_km": parsed["radius_km"],
            },
        )
    if re.search(
        r"all vessels|all available (ssb )?vessels?|show all.{0,20}vessels?|vessel inventory|"
        r"inventory|جميع السفن|كل السفن|جرد",
        q,
    ):
        add("vessel_inventory")
    if ident:
        add("exact_identifier", {"value": ident})
    if re.search(r"dataset|مجموعات البيانات", q):
        add("dataset_inventory")
    if re.search(r"events?|أحداث", q) and ident:
        add("vessel_events", {"value": ident})
    if re.search(r"history|movement|positions?|track|حركة|سجل|مسار|مواقع", q) and ident:
        add("vessel_history", {"value": ident})
    if re.search(r"coverage|تغطية|range|الفترة الزمنية", q):
        add("coverage_check", {"value": ident or "fixes"})
    if not calls:
        add("search_documents", {"query": question})
    return calls[:MAX_TOOL_CALLS]


# -------------------------------------------------------------------------- tools
def _tables(ctx: ToolContext) -> dict[str, Any]:
    from app.ssb.query import load_ssb_tables

    return load_ssb_tables(ctx.session, ctx.roles, ctx.storage)


def _tool_exact_identifier(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb.query import _find_vessel, _vessels, load_ssb_tables

    vessels = _vessels(load_ssb_tables(ctx.session, ctx.roles, ctx.storage))
    value = str(args["value"])
    v, candidates = _find_vessel(value, vessels)
    if not vessels:
        return ToolResult("exact_identifier", False, error="no SSB records permitted")
    if v is not None:
        return ToolResult(
            "exact_identifier",
            True,
            text=(
                f"CONFIRMED IDENTIFIER LINK: {v.name or v.key} - {v.key}; "
                f"MMSI {v.mmsi or '-'}; IMO {v.imo or '-'}."
            ),
            value={"name": v.name, "key": v.key, "mmsi": v.mmsi, "imo": v.imo},
            evidence=[
                {
                    "fact_type": FactType.OBSERVED,
                    "subject": v.name or v.key,
                    "value": f"{v.mmsi or ''} {v.imo or ''}".strip(),
                }
            ],
        )
    if candidates:
        names = ", ".join(sorted({c.name or c.key for c in candidates})[:8])
        return ToolResult(
            "exact_identifier",
            True,
            text=f"AMBIGUOUS NAME - NOT IDENTITY: several vessels match ({names}).",
            value={"candidates": [c.name for c in candidates]},
        )
    return ToolResult(
        "exact_identifier",
        True,
        text=f"No vessel with identifier {value} exists in the ingested SSB records.",
        value=None,
    )


def _tool_vessel_inventory(_args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb import inventory as INV

    inv = INV.build_inventory(ctx.session, ctx.roles, ctx.storage)
    st = inv.stats()
    text = (
        f"Vessel inventory: {st['identities']['confirmed']} confirmed identifier components, "
        f"{st['identities']['conflicts']} identity conflicts (never merged), "
        f"{st['ambiguous_names']} names with several identities, "
        f"{st['name_only_rows']} name-only mentions, "
        f"{st['mmsi']['invalid']} invalid MMSI and {st['imo']['invalid']} invalid IMO; "
        f"{len(inv.datasets_seen)} datasets examined."
    )
    coverage = Coverage(
        subject_requested="all SSB vessels",
        subject_matched="ingested structured SSB records",
        datasets_examined=sorted(inv.datasets_seen),
        records_considered=st["records_examined"],
        limitations=[
            "A confirmed identifier component is not a unique physical vessel; "
            "conflicts and name-only mentions are reported separately."
        ],
    )
    return ToolResult("vessel_inventory", True, text=text, value=st, coverage=coverage)


def _tool_vessel_history(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb import structured as S
    from app.ssb.query import _find_vessel, _vessels, _history_answer, load_ssb_tables

    tables = _tables(ctx)
    vessels = _vessels(tables)
    v, _ = _find_vessel(str(args.get("value", "")), vessels)
    if v is None or "fixes" not in tables:
        return ToolResult("vessel_history", False, error="vessel or fixes not available")
    own = [f for f in S.parse_fixes(tables["fixes"]["rows"]) if f.vessel_key == v.key or (v.mmsi and f.mmsi == v.mmsi)]
    own = S.ordered(own)
    span = S.time_span(own)
    dist = S.distance_summary(own)
    gaps = S.detect_gaps(own, 360)
    text = (
        f"{v.name or v.key} ({v.key}): {len(own)} AIS fixes, "
        f"{span['first']} to {span['last']}, {dist['track_km']} km along track "
        f"({dist['straight_km']} km endpoints), {len(gaps)} gaps over 6 h."
    )
    coverage = Coverage(
        subject_requested=str(args.get("value", "")),
        subject_matched=v.name or v.key,
        time_available=(span["first"], span["last"]),
        datasets_examined=["fixes"],
        records_considered=len(own),
        limitations=["Sparse AIS coverage: not a continuous track; no cause is attributed to gaps."],
    )
    return ToolResult("vessel_history", True, text=text, value={"fixes": len(own)}, coverage=coverage)


def _tool_nearby(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb import structured as S
    from app.ssb.query import _all_vessel_proximity, load_ssb_tables

    tables = _tables(ctx)
    if "fixes" not in tables:
        return ToolResult("nearby_vessels", False, error="fixes not permitted")
    fixes = S.parse_fixes(tables["fixes"]["rows"])
    if not fixes:
        return ToolResult("nearby_vessels", False, error="no fixes")
    end = max(f.at for f in fixes) + timedelta(seconds=1)
    start = end - timedelta(hours=float(args.get("hours", 24)))
    out = _all_vessel_proximity(
        fixes,
        [],
        start,
        end,
        delta_minutes=float(args.get("minutes", 30)),
        radius_km=float(args.get("radius_km", 2)),
        max_results=20,
        max_candidates=ctx.settings.ssb_proximity_max_candidates,
    )
    lines = [
        "POSSIBLE ASSOCIATION - NOT CONFIRMED",
        f"Search {start:%Y-%m-%d %H:%M} - {end:%Y-%m-%d %H:%M} UTC, within "
        f"{args.get('minutes', 30)} min and {args.get('radius_km', 2)} km.",
        f"Candidate checks: {out['candidates']}; matching pairs: {out['pairs']}"
        + (" (candidate cap reached: partial)." if out["truncated"] else "."),
    ]
    lines += [
        f"- {p['a']} / {p['b']}: {p['minutes']} min, {p['km']} km"
        for p in out["shown"]
    ]
    lines.append("Proximity is not proof of meeting, communication, coordination or identity.")
    coverage = Coverage(
        subject_requested="vessels near each other",
        time_available=(start, end),
        datasets_examined=["fixes"],
        records_considered=out["pool"],
        result_limit=20,
        truncated=bool(out["truncated"]),
        limitations=["Positions are not necessarily simultaneous; no intent is inferred."],
    )
    return ToolResult("nearby_vessels", True, text="\n".join(lines), value=out, coverage=coverage)


def _tool_events(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb.query import _find_vessel, _vessels, load_ssb_tables

    tables = _tables(ctx)
    if "events" not in tables or "vessels" not in tables:
        return ToolResult("vessel_events", False, error="events not permitted")
    v, _ = _find_vessel(str(args.get("value", "")), _vessels(tables))
    if v is None:
        return ToolResult("vessel_events", False, error="vessel not resolved")
    rows = [
        e
        for e in tables["events"]["rows"]
        if str(e.get("vessel_key")) == v.key or (v.mmsi and str(e.get("mmsi")) == v.mmsi)
    ]
    kinds: dict[str, int] = {}
    for e in rows:
        kinds[str(e.get("kind"))] = kinds.get(str(e.get("kind")), 0) + 1
    text = f"{v.name or v.key}: {len(rows)} events matched by exact identifier ({kinds})."
    return ToolResult("vessel_events", True, text=text, value={"kinds": kinds})


def _tool_conflicts(_args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb import inventory as INV

    inv = INV.build_inventory(ctx.session, ctx.roles, ctx.storage)
    conflicts = [i for i in inv.identities.values() if i.status == "IDENTITY_CONFLICT"]
    lines = [f"Identity conflicts: {len(conflicts)} (all sides kept, none merged)."]
    for i in conflicts[:10]:
        lines.append(
            f"- {i.inventory_id}: MMSI {', '.join(sorted(i.mmsi)) or '-'}; "
            f"IMO {', '.join(sorted(i.imo)) or '-'}; names: {', '.join(i.names) or '-'}"
        )
    ambiguous = {n: ids for n, ids in inv.name_index.items() if len(ids) > 1}
    lines.append(f"Ambiguous names: {len(ambiguous)}.")
    return ToolResult("identity_conflicts", True, text="\n".join(lines), value=ambiguous)


def _tool_datasets(_args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb.query import dataset_inventory

    entries = dataset_inventory(ctx.session, ctx.roles)
    ingested = sum(1 for e in entries if e.get("ingestion_status") == "ingested")
    missing = [e["dataset_id"] for e in entries if e.get("ingestion_status") == "not_ingested"]
    text = (
        f"Dataset families: {len(entries)} ({ingested} ingested, {len(missing)} not ingested). "
        f"Not ingested: {', '.join(missing[:10])}{'...' if len(missing) > 10 else ''}"
    )
    coverage = Coverage(
        datasets_examined=sorted({str(e.get("dataset_id")) for e in entries if e.get("ingestion_status") == "ingested"}),
        missing_sources=missing,
    )
    return ToolResult("dataset_inventory", True, text=text, value=entries, coverage=coverage)


def _tool_coverage(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from app.ssb.query import _coverage_dataset, _dataset_coverage

    value = str(args.get("value") or "fixes")
    dataset = _coverage_dataset(value)
    if dataset == "gnss":
        return ToolResult(
            "coverage_check", True, text="observations/gps: not ingested - coverage not verified."
        )
    lines, ranges, _meta = _dataset_coverage(ctx.session, ctx.roles, ctx.storage, dataset)
    return ToolResult("coverage_check", True, text="\n".join(lines), value=ranges)


def _tool_search(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    if ctx.retriever is None:
        return ToolResult("search_documents", False, error="no retriever in this context")
    res = ctx.retriever.search(str(args["query"]), ctx.roles, top_k=int(args.get("k", 6)))
    lines = [f"Document search: {len(res.hits)} passages above threshold."]
    lines += [f"- [{i + 1}] {h.file_name} {h.page or ''}: {h.text[:180]}" for i, h in enumerate(res.hits)]
    coverage = Coverage(
        subject_requested=str(args["query"]),
        records_considered=len(res.candidates),
        result_limit=int(args.get("k", 6)),
        limitations=["Semantic + lexical retrieval; no time filter applied."]
        + (["Translation was used for keyword search."] if res.translation else []),
    )
    return ToolResult("search_documents", True, text="\n".join(lines), value=res, coverage=coverage)


_RUNNERS = {
    "exact_identifier": _tool_exact_identifier,
    "vessel_inventory": _tool_vessel_inventory,
    "vessel_history": _tool_vessel_history,
    "nearby_vessels": _tool_nearby,
    "vessel_events": _tool_events,
    "identity_conflicts": _tool_conflicts,
    "dataset_inventory": _tool_datasets,
    "coverage_check": _tool_coverage,
    "search_documents": _tool_search,
}


# ---------------------------------------------------------------------- execute
def execute_plan(plan: list[ToolCall], ctx: ToolContext, trace: PlanTrace) -> list[ToolResult]:
    """Validate and run at most ``MAX_TOOL_CALLS`` tools, recording every step."""
    results: list[ToolResult] = []
    t0 = time.perf_counter()
    for call in plan[:MAX_TOOL_CALLS]:
        spec = TOOLS.get(call.tool)
        if spec is None:
            trace.steps.append(PlanStep(call.tool, call.args, False, error="unknown tool"))
            continue
        try:
            args = spec.input_model(**call.args).model_dump()
        except ValidationError as exc:
            trace.steps.append(
                PlanStep(call.tool, call.args, False, error=f"invalid arguments: {exc.errors()[:2]}")
            )
            continue
        start = time.perf_counter()
        runner = _RUNNERS[call.tool]
        try:
            result = runner(args, ctx)
        except Exception as exc:  # noqa: BLE001 - a tool failure must not kill the request
            result = ToolResult(call.tool, False, error=f"{type(exc).__name__}: {exc}"[:300])
        result.seconds = round(time.perf_counter() - start, 3)
        results.append(result)
        trace.steps.append(
            PlanStep(
                call.tool,
                args,
                result.ok,
                result.error,
                result.seconds,
                spec.output_kind,
                len(result.evidence),
            )
        )
    trace.total_s = round(time.perf_counter() - t0, 3)
    if not any(r.ok for r in results):
        trace.answer_state = "not_retrieved"
    return results


@dataclass
class Investigation:
    """Sectioned answer plus its ledger-free trace (Phase 3.6)."""

    question: str
    language: str
    sections: dict[str, list[str]]
    trace: PlanTrace
    coverage: list[Coverage] = field(default_factory=list)
    ledger_summary: dict[str, Any] = field(default_factory=dict)

    def text(self) -> str:
        order = [
            ("documentary", "Documentary observations"),
            ("structured", "Structured observations"),
            ("calculated", "Deterministic calculations"),
            ("conflicts", "Identity conflicts"),
            ("unresolved", "Unresolved questions"),
            ("coverage", "Coverage limitations"),
        ]
        ar = self.language == "ar"
        out: list[str] = []
        for key, title in order:
            lines = self.sections.get(key) or []
            if not lines:
                continue
            out.append(title if not ar else {
                "documentary": "ملاحظات وثائقية",
                "structured": "ملاحظات منظمة",
                "calculated": "حسابات حتمية",
                "conflicts": "تعارضات الهوية",
                "unresolved": "أسئلة غير محسومة",
                "coverage": "قيود التغطية",
            }[key])
            out.extend(lines)
            out.append("")
        return "\n".join(out).strip()


def investigate(question: str, ctx: ToolContext) -> Investigation:
    """Run the bounded plan and group the results into the required sections."""
    lang = ctx.lang
    plan = make_plan(question, lang)
    trace = PlanTrace(question, lang, "investigation")
    results = execute_plan(plan, ctx, trace)
    sections: dict[str, list[str]] = {
        "documentary": [],
        "structured": [],
        "calculated": [],
        "conflicts": [],
        "unresolved": [],
        "coverage": [],
    }
    coverage: list[Coverage] = []
    for r in results:
        if not r.ok:
            sections["unresolved"].append(f"- {r.tool}: {r.error}")
            continue
        if r.tool == "search_documents":
            sections["documentary"].append(r.text)
        elif r.tool in ("identity_conflicts",):
            sections["conflicts"].append(r.text)
        elif r.tool in ("vessel_history", "nearby_vessels"):
            sections["calculated"].append(r.text)
        else:
            sections["structured"].append(r.text)
        if r.coverage is not None:
            coverage.append(r.coverage)
            sections["coverage"].extend(r.coverage.statements(lang))
    if not any(sections[k] for k in ("documentary", "structured", "calculated")):
        sections["unresolved"].append(
            "No supported evidence was found for this question." if lang == "en" else "لم يتم العثور على أدلة مدعومة لهذا السؤال."
        )
    return Investigation(question, lang, sections, trace, coverage)
