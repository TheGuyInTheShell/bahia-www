"""Graph walk shared by the deterministic replay and the worker handler.

It exists so the two cannot diverge. If each had its own loop, "the test still
passes" would stop being evidence of anything: two execution semantics would
clear the same suite.

The walk never touches the database. Persisting the trace belongs to whoever
invokes it, which is exactly what lets `replay()` reuse it unchanged.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TypedDict, cast

from src.addons.automations.domain.types import (
    ErrorType,
    ExecutionMode,
    ExecutionStatus,
    JsonObject,
    NodeEnvelope,
    NodeStatus,
    validate_envelope,
)
from src.addons.automations.runtime.contracts import NodeContext
from src.addons.automations.runtime.graph import CompiledGraph
from src.addons.automations.runtime.registry import get_node, get_node_definition

# ponytail: safety guard until the product defines a configurable limit. It is
# the same `_MAX_NODES` the engine had, exported so the UI can warn before the
# runtime rejects the graph (FR-033).
MAX_NODES = 100

class NodeTrace(TypedDict):
    node_id: str
    node_type: str
    selected_ports: list[str]
    status: NodeStatus
    attempt: int
    input: NodeEnvelope
    output: NodeEnvelope
    error_type: ErrorType | None
    error_message: str | None


class WalkResult(TypedDict):
    status: ExecutionStatus
    error_type: ErrorType | None
    error_message: str | None
    external_call_count: int
    node_trace: list[NodeTrace]
    saw_handled_error: bool


class WalkHooks:
    """Walk callbacks. All optional: the replay uses none of them."""

    def __init__(
        self,
        *,
        on_node: Callable[[NodeTrace], Awaitable[None]] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        self.on_node = on_node
        self.should_cancel = should_cancel

    async def emit(self, trace: NodeTrace) -> None:
        if self.on_node is not None:
            await self.on_node(trace)

    def cancelled(self) -> bool:
        return self.should_cancel is not None and self.should_cancel()


async def walk_graph(
    compiled: CompiledGraph,
    envelope: NodeEnvelope,
    *,
    mode: ExecutionMode = "test",
    automation_id: str = "replay",
    version_id: str = "replay",
    execution_id: str = "replay",
    owner_id: int | None = None,
    hooks: WalkHooks | None = None,
) -> WalkResult:
    """Walks the graph following the `selected_ports` each handler returns."""
    callbacks = hooks or WalkHooks()
    port_targets = compiled.port_targets

    queue: list[tuple[str, NodeEnvelope]] = []
    for node_id in compiled.start_nodes:
        node = compiled.nodes[node_id]
        if node.is_trigger:
            for target in compiled.outgoing.get(node_id, ()):
                queue.append((target, envelope))
        else:
            queue.append((node_id, envelope))

    trace: list[NodeTrace] = []
    external_calls = 0
    saw_handled_error = False
    steps = 0

    while queue:
        if steps >= MAX_NODES:
            return _stop(
                "failed",
                "node",
                f"graph_too_large: more than {MAX_NODES} steps",
                external_calls,
                trace,
                saw_handled_error,
            )
        steps += 1
        node_id, current = queue.pop(0)
        node = compiled.nodes[node_id]
        try:
            handler = get_node(node.type)
            definition = get_node_definition(node.type)
        except KeyError as exc:
            return _stop(
                "failed", "node", str(exc.args[0]), external_calls, trace, saw_handled_error
            )
        if definition.external:
            external_calls += 1
        # A port is only allowed if something is listening on it. The definition
        # says which ports *exist*; `port_targets` says which ones go anywhere.
        # Reading the definition alone made an unconnected `error` port look
        # handled: the node selected it, the queue got nothing, and the run ended
        # `completed_with_errors` having done nothing at all.
        allowed = [
            port for port in definition.output_ports if (node_id, port) in port_targets
        ]
        if definition.allow_error_output and (node_id, "error") in port_targets:
            allowed = allowed + ["error"]
        context = NodeContext(
            config=cast(JsonObject, dict(node.config)),
            mode=mode,
            automation_id=automation_id,
            version_id=version_id,
            execution_id=execution_id,
            allowed_ports=allowed,
        )
        if owner_id is not None:
            context["owner_id"] = owner_id
        result = await handler.execute(context, current)
        try:
            out = validate_envelope(
                {"data": result["envelope"]["data"], "error": result["envelope"]["error"]}
            )
        except ValueError as exc:
            return _stop("failed", "node", str(exc), external_calls, trace, saw_handled_error)

        failed = out["error"] is not None
        trace.append(
            NodeTrace(
                node_id=node_id,
                node_type=node.type,
                selected_ports=list(result["selected_ports"]),
                status="completed_with_errors" if failed else "completed",
                attempt=1,
                input=current,
                output=out,
                error_type=result["error_type"],
                error_message=out["error"],
            )
        )
        await callbacks.emit(trace[-1])

        if callbacks.cancelled():
            return _stop("cancelled", None, None, external_calls, trace, saw_handled_error)

        if node.type == "finish":
            # ponytail: Finish is terminal; an error reaching it is
            # completed_with_errors (US5), not an engine failure.
            if failed:
                saw_handled_error = True
            continue
        if failed and not result["selected_ports"]:
            return _stop(
                "failed",
                result["error_type"] or "node",
                out["error"],
                external_calls,
                trace,
                saw_handled_error,
            )
        if failed:
            saw_handled_error = True
        for port in result["selected_ports"]:
            for target in port_targets.get((node_id, port), ()):
                queue.append((target, out))

    return WalkResult(
        status="completed_with_errors" if saw_handled_error else "completed",
        error_type="code" if saw_handled_error else None,
        error_message=None,
        external_call_count=external_calls,
        node_trace=trace,
        saw_handled_error=saw_handled_error,
    )


def _stop(
    status: ExecutionStatus,
    error_type: ErrorType | None,
    error_message: str | None,
    external_calls: int,
    trace: list[NodeTrace],
    saw_handled_error: bool,
) -> WalkResult:
    return WalkResult(
        status=status,
        error_type=error_type,
        error_message=error_message,
        external_call_count=external_calls,
        node_trace=trace,
        saw_handled_error=saw_handled_error,
    )


__all__ = [
    "MAX_NODES",
    "NodeTrace",
    "WalkHooks",
    "WalkResult",
    "walk_graph",
]
