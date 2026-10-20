"""Nodo Finish: cierra una rama sin salidas."""

from __future__ import annotations

from typing import cast

from src.addons.automations.domain.types import ErrorType, NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node


class FinishNode(NodeBase):
    type = "finish"
    label = "Finish"
    icon = "check"
    description = "Cierra la rama. No tiene salidas: el flujo termina aquí."
    category = "control"
    output_ports = ()
    # Sin modelo a propósito: no hay nada que configurar. `config_form_render`
    # lo dice y `config_verify_payload` acepta cualquier objeto.
    config = None
    # Es el destino del error, no uno que lo rechace.
    rejects_error_input = False

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        # `handled=True` aunque llegue con error: un `finish` es donde el error
        # se consume, y no reconducirlo a un puerto que ya no existe es lo que
        # evita que un flujo muera buscando un consumidor de `error`.
        return NodeResult(
            envelope=envelope,
            selected_ports=[],
            error_type=cast("ErrorType | None", "code") if envelope["error"] else None,
            handled=True,
        )


NODE = FinishNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["FinishNode", "NODE"]
