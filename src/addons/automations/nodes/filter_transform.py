"""Nodo Filter / Transform: deja, quita o fija campos de cada registro."""

from __future__ import annotations

from typing import Literal, cast

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import JsonObject, NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import success


class FilterOperationConfig(BaseModel):
    op: Literal["keep", "drop", "set"] = Field(
        title="Operación",
        description="`keep` deja solo ese campo, `drop` lo quita, `set` le asigna `valor`.",
        json_schema_extra={"ui": {"widget": "select"}},
    )
    field: str = Field(
        min_length=1,
        title="Campo",
        description="Nombre del campo sobre el registro.",
    )
    value: str | int | float | bool | None = Field(
        default=None,
        title="Valor",
        description="Solo lo usa `set`.",
    )


class FilterTransformConfig(BaseModel):
    operations: list[FilterOperationConfig] = Field(
        default_factory=list,
        title="Operaciones",
        description="En orden: primero los `keep`, luego los `drop`, luego los `set`.",
    )


class FilterTransformNode(NodeBase):
    type = "filter_transform"
    label = "Filter / Transform"
    icon = "filter"
    description = "Limpia cada registro: deja, quita o fija campos."
    category = "data"
    config = FilterTransformConfig

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        operations = cast(
            "list[dict[str, object]]",
            cast("dict[str, object]", context["config"])["operations"],
        )
        keep = {str(op["field"]) for op in operations if op["op"] == "keep"}
        drop = {str(op["field"]) for op in operations if op["op"] == "drop"}
        sets = [op for op in operations if op["op"] == "set"]
        result: list[JsonObject] = []
        for record in envelope["data"]:
            transformed = dict(record)
            if keep:
                transformed = {k: v for k, v in transformed.items() if k in keep}
            for key in drop:
                transformed.pop(key, None)
            for op in sets:
                transformed[str(op["field"])] = cast("JsonObject", op["value"])
            result.append(cast("JsonObject", transformed))
        return success(NodeEnvelope(data=result, error=envelope["error"]))


NODE = FilterTransformNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = [
    "FilterOperationConfig",
    "FilterTransformConfig",
    "FilterTransformNode",
    "NODE",
]
