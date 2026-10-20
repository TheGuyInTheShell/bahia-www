"""Deterministic engine replay (spec 020, T053).

Walks a compiled `AutomationGraph` with no database, no network and no real
clock: everything injectable travels in the `ReplayRequest`. Integration handlers
never reach the network here; the tests register stubs and `external_call_count`
only counts attempts at nodes whose registered definition marks them external.

The walk itself lives in `walk.py` and is shared with the worker handler, so the
deterministic semantics and the persisted ones cannot drift apart.
"""

from __future__ import annotations

from typing import TypedDict

from src.addons.automations.domain.types import (
    ErrorType,
    ExecutionMode,
    ExecutionStatus,
    NodeEnvelope,
)
from src.addons.automations.runtime.graph import GraphValidationError, compile_graph
from src.addons.automations.runtime.walk import NodeTrace, walk_graph

__all__ = ["NodeTrace", "ReplayRequest", "ReplayResult", "replay"]


class ReplayRequest(TypedDict, total=False):
    graph: object
    envelope: NodeEnvelope
    mode: ExecutionMode
    event_key: str
    seen_keys: set[str]
    automation_id: str
    version_id: str
    execution_id: str


class ReplayResult(TypedDict):
    status: ExecutionStatus
    error_type: ErrorType | None
    external_call_count: int
    effective_execution_count: int
    duplicate_count: int
    node_trace: list[NodeTrace]
    deterministic: bool


def _shortcut(
    status: ExecutionStatus, error_type: ErrorType | None, duplicate: int
) -> ReplayResult:
    return ReplayResult(
        status=status,
        error_type=error_type,
        external_call_count=0,
        effective_execution_count=0 if duplicate else 1,
        duplicate_count=duplicate,
        node_trace=[],
        deterministic=True,
    )


async def replay(request: ReplayRequest) -> ReplayResult:
    """Runs a graph deterministically and without external side effects."""
    seen = request.get("seen_keys", set())
    event_key = request.get("event_key", "")
    if event_key and event_key in seen:
        return _shortcut("completed", None, 1)
    if event_key:
        seen.add(event_key)

    envelope = request["envelope"]
    if envelope["error"] is not None:
        return _shortcut("failed", "trigger", 0)

    try:
        compiled = compile_graph(request["graph"])
    except GraphValidationError:
        return _shortcut("failed", "node", 0)

    walked = await walk_graph(
        compiled,
        envelope,
        mode=request.get("mode", "test"),
        automation_id=request.get("automation_id", "replay"),
        version_id=request.get("version_id", "replay"),
        execution_id=request.get("execution_id", "replay"),
    )
    return ReplayResult(
        status=walked["status"],
        error_type=walked["error_type"],
        external_call_count=walked["external_call_count"],
        effective_execution_count=1,
        duplicate_count=0,
        node_trace=walked["node_trace"],
        deterministic=True,
    )
