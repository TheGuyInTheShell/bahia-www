"""Nodo Loop: ejecuta la rama una vez por elemento de `data`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import cast

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import JsonObject, NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import error_result, success

Operation = Callable[[NodeContext, NodeEnvelope], Awaitable[NodeResult]]


class LoopConfig(BaseModel):
    max_iterations: int = Field(
        default=100,
        ge=1,
        le=1_000,
        title="Iteraciones máximas",
        description="Corta en `limit` en vez de procesarlo todo.",
        json_schema_extra={"ui": {"widget": "number"}},
    )


class LoopNode(NodeBase):
    type = "loop"
    label = "Loop / For each"
    icon = "repeat"
    description = "Ejecuta la rama por cada elemento. Si hay más de los permitidos, sale por `limit`."
    category = "flow"
    output_ports = ("output", "limit", "error")
    config = LoopConfig

    def __init__(self, operation: Operation | None = None) -> None:
        self.operation = operation

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        limit = cast("int", cast("dict[str, object]", context["config"])["max_iterations"])
        items = envelope["data"][:limit]
        truncated = len(envelope["data"]) > limit
        if self.operation is None:
            return success(
                NodeEnvelope(data=items, error=None),
                ["limit"] if truncated else ["output"],
            )
        output: list[JsonObject] = []
        for item in items:
            result = await self.operation(context, NodeEnvelope(data=[item], error=None))
            if result["envelope"]["error"] is not None:
                return error_result(
                    context,
                    result["envelope"],
                    "loop_item_error",
                    result["envelope"]["error"] or "Loop item failed",
                    result["error_type"] or "node",
                )
            output.extend(result["envelope"]["data"])
        return success(
            NodeEnvelope(data=output, error=None),
            ["limit"] if truncated else ["output"],
        )


NODE = LoopNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["LoopConfig", "LoopNode", "NODE", "Operation"]
