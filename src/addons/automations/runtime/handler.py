"""Worker handler: runs the graph and persists one trace per node.

This is the path with side effects. `replay()` is the deterministic path; the two
share `walk_graph`, so there is a single execution semantics.

Every write goes through `domain/redaction.py`: a `NodeExecution` stores neither a
Telegram token nor the upstream body. See `execution-worker.md`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol, cast
from uuid import UUID

from src.addons.automations.domain.redaction import redact_object
from src.addons.automations.domain.secrets import restore_definition
from src.addons.automations.domain.schemas import AutomationVersionRead, NodeExecutionCreate
from src.addons.automations.domain.types import ExecutionMode, NodeEnvelope, NodeType
from src.addons.automations.runtime.graph import GraphValidationError, compile_graph
from src.addons.automations.runtime.walk import NodeTrace, WalkHooks, walk_graph

# Traces get long and a trace is not the deliverable: cap it explicitly rather
# than hoping a node stays polite.
MAX_PAYLOAD_CHARS = 4000
TRUNCATION_SUFFIX = "...[truncated]"


class ExecutionStore(Protocol):
    """Everything the handler needs from persistence. The addon wires the real one.

    Every method is positional-only (`/`). That is not style: for a structural
    Protocol the parameter *names* are part of the match, so renaming one here
    silently invalidates every implementer — the test stub stopped satisfying
    this Protocol the first time `trigger_id` became `event_key`, with no
    runtime error anywhere. Positional-only says "the name is mine, not yours",
    which is true: `run_execution` below calls all of them positionally.
    """

    async def load_version(self, version_id: int, /) -> AutomationVersionRead | None: ...

    async def load_envelope(self, event_key: str, /) -> NodeEnvelope: ...

    async def load_owner_id(self, execution_id: int, /) -> int | None: ...

    async def mark_running(self, execution_id: int, /) -> None: ...

    async def is_cancelled(self, execution_id: int, /) -> bool: ...

    async def save_trace(self, execution_id: int, payload: NodeExecutionCreate, /) -> None: ...

    async def close(
        self,
        execution_id: int,
        status: str,
        error_type: str | None,
        error_message: str | None,
        started_at: datetime,
        finished_at: datetime,
        /,
    ) -> None: ...


@dataclass
class ExecutionOutcome:
    status: str
    error_type: str | None
    error_message: str | None
    node_count: int


def safe_payload(envelope: NodeEnvelope) -> dict[str, object]:
    """Redact and truncate before it ever reaches the database."""
    redacted = redact_object(dict(envelope))
    text = json.dumps(redacted, default=str)
    if len(text) <= MAX_PAYLOAD_CHARS:
        return dict(redacted)
    return {
        "data": [],
        "error": redacted.get("error"),
        "truncated": True,
        "preview": text[:MAX_PAYLOAD_CHARS] + TRUNCATION_SUFFIX,
    }


async def run_execution(
    execution_id: UUID,
    execution_row_id: int,
    version_id: int,
    event_key: str,
    mode: ExecutionMode,
    store: ExecutionStore,
) -> ExecutionOutcome:
    """Runs one execution to its final status, persisting a trace per node.

    `event_key` is the `event_id` of the execution row, not the trigger node id:
    the store looks the pending envelope up by it, and two runs of one trigger
    node would collide on the node id alone.
    """
    version = await store.load_version(version_id)
    if version is None:
        finished_at = datetime.now(timezone.utc)
        await store.close(
            execution_row_id,
            "failed",
            "node",
            "version_not_found",
            datetime.now(timezone.utc),
            finished_at,
        )
        return ExecutionOutcome("failed", "node", "version_not_found", 0)

    await store.mark_running(execution_row_id)
    started_at = datetime.now(timezone.utc)
    try:
        compiled = compile_graph(
            restore_definition(version.definition_json),
            require_trigger=True,
            require_reachable=True,
        )
    except GraphValidationError as exc:
        finished_at = datetime.now(timezone.utc)
        await store.close(execution_row_id, "failed", "node", str(exc), started_at, finished_at)
        return ExecutionOutcome("failed", "node", str(exc), 0)

    envelope = await store.load_envelope(event_key)
    load_owner_id = getattr(store, "load_owner_id", None)
    owner_id = await load_owner_id(execution_row_id) if load_owner_id else None
    saved = 0
    cancelled = False

    async def persist(trace: NodeTrace) -> None:
        """Persists one trace row and refreshes the cancellation flag.

        Checking the flag here rather than through a second callback is what
        makes `POST /cancel` actually stop a run: by the time we ask, the node
        has finished, so the check lands mid-walk instead of only at the start.
        """
        nonlocal saved, cancelled
        await store.save_trace(
            execution_row_id,
            NodeExecutionCreate(
                execution_id=execution_row_id,
                node_id=trace["node_id"],
                # ponytail: the registry accepts any string as a node type, so
                # the `NodeType` literal is a documentation-grade union, not a
                # runtime gate. Narrow here instead of widening the column.
                node_type=trace["node_type"],
                status=trace["status"],
                attempt=trace["attempt"],
                input_json=safe_payload(trace["input"]),
                output_json=safe_payload(trace["output"]),
                # The walk already knows; persisting it is what lets the editor
                # name the port instead of inferring one from the payload.
                selected_ports=list(trace["selected_ports"]),
                error_type=trace["error_type"],
                error_message=trace["error_message"],
                started_at=started_at,
                finished_at=datetime.now(timezone.utc),
            ),
        )
        saved += 1
        if not cancelled:
            cancelled = await store.is_cancelled(execution_row_id)

    walked = await walk_graph(
        compiled,
        envelope,
        mode=mode,
        execution_id=str(execution_id),
        owner_id=owner_id,
        hooks=WalkHooks(on_node=persist, should_cancel=lambda: cancelled),
    )
    finished_at = datetime.now(timezone.utc)
    await store.close(
        execution_row_id,
        walked["status"],
        walked["error_type"],
        walked["error_message"],
        started_at,
        finished_at,
    )
    return ExecutionOutcome(
        walked["status"],
        walked["error_type"],
        walked["error_message"],
        saved,
    )


__all__ = [
    "MAX_PAYLOAD_CHARS",
    "TRUNCATION_SUFFIX",
    "ExecutionOutcome",
    "ExecutionStore",
    "run_execution",
    "safe_payload",
]
