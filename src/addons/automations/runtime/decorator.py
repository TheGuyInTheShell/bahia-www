"""Decorador `@automation_node` para registrar nodos de un addon externo.

El registro ocurre al importarse el módulo, de forma que el `node_modules`
declarado en el manifest del addon basta para publicar un nodo. No hay
argumentos: la clase es la única fuente de su metadata, y un override aquí
sería un segundo sitio donde el tipo y sus puertos pueden desincronizarse.

    @automation_node
    class MyNode(NodeBase):
        type = "my_custom"
        label = "My Custom"
        config = MyConfig

        async def execute(self, context, envelope): ...
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, TypeVar, cast

from pydantic import BaseModel

from src.addons.automations.runtime.contracts import NodeHandler
from src.addons.automations.runtime.registry import register_node

class _NodeDefinition(Protocol):
    type: str
    output_ports: object
    dynamic_output_ports: object


class _AutomationNode(Protocol):
    type: str
    label: str
    config: type[BaseModel] | None

    def definition(self) -> _NodeDefinition: ...


T = TypeVar("T")

# El parámetro público `type` sombrea el builtin; este alias lo conserva
# disponible para las anotaciones internas.
_Type = type


def automation_node(target: _Type[T]) -> _Type[T]:
    """Registra la clase y la devuelve, para que el módulo la use directamente."""
    from src.addons.automations.nodes.base import NodeBase
    from src.addons.automations.runtime.registry import NodeDefinition

    # La importación es local a propósito: `nodes.base` importa el registry, y
    # este módulo también. A nivel de módulo sería un ciclo.
    if not issubclass(cast("_Type[object]", target), NodeBase):
        raise ValueError("node_invalid: node must subclass NodeBase")

    instance = cast(_AutomationNode, target())  # type: ignore[operator]
    if "execute" not in vars(target):
        raise ValueError("node_invalid: node handler must implement execute()")
    # Antes de construir la definición: una clase a medio declarar no falla con
    # un `AttributeError` de un ClassVar que falta, sino diciendo qué falta.
    if not instance.type:
        raise ValueError("node_invalid: node type must be non-empty")
    if not instance.label:
        raise ValueError("node_invalid: node label must be non-empty")
    if instance.config is not None and not issubclass(instance.config, BaseModel):
        raise ValueError("node_invalid: config must be a pydantic model")

    definition = cast(NodeDefinition, instance.definition())
    if not definition.output_ports and not definition.dynamic_output_ports:
        raise ValueError("node_invalid: node requires at least one output port")

    register_node(definition.type, cast("NodeHandler", instance), definition)
    setattr(target, "__node_definition__", definition)
    return target


def iter_registered_nodes() -> list[object]:
    """Devuelve los handlers registrados, útil para diagnóstico."""
    from src.addons.automations.runtime.registry import get_node, list_nodes

    return [get_node(name) for name in list_nodes()]


__all__ = ["automation_node", "iter_registered_nodes"]
