"""Phase 3.5 - bounded planner and typed tool registry (pure parts)."""

from __future__ import annotations

from typing import Any

from app.planning.planner import (
    MAX_TOOL_CALLS,
    PlanTrace,
    ToolCall,
    ToolContext,
    execute_plan,
    make_plan,
)
from app.planning.registry import TOOLS


def _tools(question: str, lang: str = "en") -> list[str]:
    return [c.tool for c in make_plan(question, lang)]


def test_registry_has_contracts_for_every_tool() -> None:
    assert "vessel_inventory" in TOOLS and "nearby_vessels" in TOOLS
    for spec in TOOLS.values():
        assert spec.lane in ("document", "maritime", "evidence")
        assert spec.read_only and spec.permission == "chat"
        assert issubclass(spec.input_model, object)


def test_simple_questions_avoid_unnecessary_planning() -> None:
    assert _tools("Show all available SSB vessels")[0] == "vessel_inventory"
    assert _tools("Which vessels were near each other?")[0] == "nearby_vessels"
    assert _tools("Are there identity conflicts?")[0] == "identity_conflicts"
    assert _tools("What does the report say about the Red Sea?") == ["search_documents"]


def test_multi_part_questions_combine_tools() -> None:
    calls = _tools(
        "For MMSI 636018325 show its history and events, and are there identity conflicts?"
    )
    assert "exact_identifier" in calls
    assert "vessel_history" in calls
    assert "vessel_events" in calls
    assert "identity_conflicts" in calls
    assert len(calls) <= MAX_TOOL_CALLS


def test_plans_are_deduplicated_and_bounded() -> None:
    calls = make_plan("all vessels inventory proximity conflicts MMSI 636018325 datasets coverage")
    names = [c.tool for c in calls]
    assert len(names) == len(set(names))
    assert len(names) <= MAX_TOOL_CALLS


def test_unknown_tool_and_invalid_arguments_are_recorded_not_raised() -> None:
    ctx = ToolContext(session=object(), storage=object(), roles=[], settings=object())  # type: ignore[arg-type]
    trace = PlanTrace("q", "en", "test")
    results = execute_plan(
        [ToolCall("no_such_tool"), ToolCall("nearby_vessels", {"minutes": -5})], ctx, trace
    )
    assert results == []
    assert [s.ok for s in trace.steps] == [False, False]
    assert "unknown tool" in trace.steps[0].error
    assert "invalid arguments" in trace.steps[1].error


def test_trace_serializes_without_secrets() -> None:
    trace = PlanTrace("q", "ar", "test")
    trace.steps.append({"x": 1})  # type: ignore[arg-type]
    data = trace.as_dict()
    assert data["language"] == "ar" and data["tool_calls"] == 1
    assert "steps" in data
    assert "password" not in str(data).lower()
