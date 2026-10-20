"""Nodo Decision: primera regla que coincide gana (spec 020, decision-node.md)."""

from __future__ import annotations

from typing import cast

from pydantic import BaseModel, Field

from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.domain.types import NodeEnvelope
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.decision import DecisionRule, select_port
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import error_result, success


class DecisionRuleConfig(BaseModel):
    when: str = Field(
        min_length=1,
        title="Condición",
        description="data[0].precio > 100 — un campo, un operador y un número.",
        json_schema_extra={"ui": {"widget": "code", "rows": 3}},
    )
    port: str = Field(
        min_length=1,
        title="Puerto de salida",
        description="Puerto al que salta si la condición se cumple.",
    )


class DecisionConfig(BaseModel):
    rules: list[DecisionRuleConfig] = Field(
        min_length=1,
        title="Reglas",
        description="Se evalúan en orden; gana la primera que coincide.",
    )
    else_port: str | None = Field(
        default=None,
        title="Puerto si ninguna coincide",
        description="Vacío termina la rama sin error.",
    )


class DecisionNode(NodeBase):
    type = "decision"
    label = "Decision"

    icon = "git-branch"
    description = "Bifurca por la primera regla que cumple. Sin match, el puerto por defecto."
    category = "flow"
    output_ports = ("output", "error")
    dynamic_output_ports = True
    config = DecisionConfig

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        settings = cast("dict[str, object]", context["config"])
        try:
            port = select_port(
                cast("list[DecisionRule]", settings["rules"]),
                envelope["data"],
                cast("str | None", settings["else_port"]),
            )
        except ValueError:
            return error_result(
                context,
                envelope,
                "decision_condition_invalid",
                "Decision condition is invalid",
            )
        return success(envelope, [port] if port else [])


NODE = DecisionNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["DecisionConfig", "DecisionNode", "DecisionRuleConfig", "NODE"]
