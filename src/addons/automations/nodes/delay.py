"""Nodo Delay: espera antes de dejar pasar la rama."""

from __future__ import annotations

import asyncio
from typing import cast

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import success


class DelayConfig(BaseModel):
    seconds: float = Field(
        default=0.0,
        ge=0,
        le=86_400,
        title="Segundos",
        description="Espera antes de continuar. Máximo un día.",
        json_schema_extra={"ui": {"widget": "number"}},
    )


class DelayNode(NodeBase):
    type = "delay"
    label = "Delay / Wait"
    icon = "hourglass"
    description = "Espera N segundos y sigue. Un input con error no espera."
    category = "flow"
    config = DelayConfig

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        await asyncio.sleep(cast("float", cast("dict[str, object]", context["config"])["seconds"]))
        return success(envelope)


NODE = DelayNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["DelayConfig", "DelayNode", "NODE"]
