"""Nodo Retry: reintenta la operación con backoff exponencial."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import cast

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import error_result, success

Operation = Callable[[NodeContext, NodeEnvelope], Awaitable[NodeResult]]
Sleep = Callable[[float], Awaitable[None]]


class RetryConfig(BaseModel):
    max_attempts: int = Field(
        default=3,
        ge=1,
        le=10,
        title="Intentos",
        description="Cuántas veces se intenta, incluida la primera.",
        json_schema_extra={"ui": {"widget": "number"}},
    )
    backoff_seconds: float = Field(
        default=0.0,
        ge=0,
        le=3_600,
        title="Espera inicial",
        description="Se duplica en cada reintento. 0 no espera.",
        json_schema_extra={"ui": {"widget": "number"}},
    )


class RetryNode(NodeBase):
    type = "retry"
    label = "Retry"
    icon = "refresh-cw"
    description = "Reintenta la operación hasta N veces, con espera creciente."
    category = "flow"
    output_ports = ("success", "error")
    config = RetryConfig

    def __init__(
        self, operation: Operation | None = None, sleep: Sleep = asyncio.sleep
    ) -> None:
        # La operación la inyecta el engine; sin ella este nodo no tiene nada
        # que reintentar y lo dice en vez de fingir que sí.
        self.operation = operation
        self.sleep = sleep

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        if self.operation is None:
            return error_result(
                context, envelope, "retry_not_configured", "Retry operation is not configured"
            )
        settings = cast("dict[str, object]", context["config"])
        attempts = cast("int", settings["max_attempts"])
        backoff = cast("float", settings["backoff_seconds"])
        last: NodeResult | None = None
        for attempt in range(attempts):
            try:
                last = await self.operation(context, envelope)
            except Exception:
                last = None
            if last is not None and last["envelope"]["error"] is None:
                if not last["selected_ports"]:
                    last["selected_ports"] = ["output"]
                return last
            if attempt + 1 < attempts and backoff:
                await self.sleep(backoff * (2**attempt))
        if last is not None:
            return error_result(
                context,
                last["envelope"],
                "retry_exhausted",
                last["envelope"]["error"] or "Retry attempts exhausted",
                last["error_type"] or "node",
            )
        return error_result(
            context, envelope, "retry_exhausted", "Retry attempts exhausted"
        )


NODE = RetryNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["NODE", "Operation", "RetryConfig", "RetryNode", "Sleep"]
