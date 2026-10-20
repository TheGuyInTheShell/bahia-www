"""Nodo Merge: reúne varias ramas en un solo registro de salida."""

from __future__ import annotations

import asyncio
from typing import cast

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import JsonObject, NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import error_result, success


class MergeConfig(BaseModel):
    branches: list[str] = Field(
        min_length=1,
        title="Ramas a esperar",
        description="Nombres de puerto. La salida se dispara cuando llegaron todas.",
        json_schema_extra={"ui": {"widget": "strings", "placeholder": "izquierda"}},
    )


class MergeNode(NodeBase):
    type = "merge"
    label = "Merge"
    icon = "git-merge"
    description = "Espera a que lleguen todas las ramas configuradas y las une en una."
    category = "flow"
    input_ports = ("input",)
    output_ports = ("merged", "error")
    dynamic_input_ports = True
    config = MergeConfig
    # Acumula `data` sin mirar el error del sobre: un error en una rama no
    # invalida lo que ya llegó por las otras.
    rejects_error_input = False

    def __init__(self) -> None:
        # El estado vive en la instancia y se borra al completar: un merge que
        # nunca recibe todas las ramas dejaría la ejecución colgada de memoria.
        self._pending: dict[str, dict[str, list[JsonObject]]] = {}
        self._lock = asyncio.Lock()

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        settings = cast("dict[str, object]", context["config"])
        branches = cast("list[str]", settings["branches"])
        branch = context["config"].get("branch")
        if not isinstance(branch, str) or branch not in branches:
            # ponytail: nothing in the walk sets `branch`, so this node cannot
            # succeed outside a test. It needs the *target* port of the edge it
            # arrived on, and `compile_graph` does not keep it. See
            # `specs/020-automations-addon/node-catalog.md`.
            return error_result(
                context, envelope, "merge_branch_unknown", "Merge branch is not configured"
            )
        key = context["execution_id"]
        async with self._lock:
            pending = self._pending.setdefault(key, {})
            pending[branch] = list(envelope["data"])
            if not all(name in pending for name in branches):
                return success(envelope, [])
            merged = [record for name in branches for record in pending[name]]
            del self._pending[key]
        return success(NodeEnvelope(data=merged, error=None), ["merged"])


NODE = MergeNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["MergeConfig", "MergeNode", "NODE"]
