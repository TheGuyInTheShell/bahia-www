"""Registries tipados de nodos, triggers y metadata de configuración.

Una `NodeDefinition` o una `TriggerDefinition` no se escribe a mano: sale de los
`ClassVar` de la clase con `definition()`. Aquí solo vive el almacenamiento y
la resolución, de modo que la definición y la clase no pueden separarse.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from src.addons.automations.config import ConfigurableMixin
from src.addons.automations.runtime.contracts import NodeHandler, TriggerAdapter
from src.addons.automations.runtime.expressions import (
    ExpressionError,
    validate_expression_templates,
)


@dataclass(frozen=True)
class NodeDefinition:
    type: str
    version: int
    label: str
    category: str
    description: str = ""
    # Nombre de lucide. Lo declara la clase y la palette lo sirve, de modo que
    # el glifo de un nodo vive junto a su código y no en un mapa de presentación.
    icon: str = "boxes"
    input_ports: tuple[str, ...] = ("input",)
    output_ports: tuple[str, ...] = ("output",)
    dynamic_input_ports: bool = False
    dynamic_output_ports: bool = False
    # El schema ya serializado: es lo que viaja por la API y lo que renderiza
    # el formulario, así que la definición guarda el documento y no la clase.
    configuration_schema: dict[str, object] | None = None
    allow_error_output: bool = True
    external: bool = False


@dataclass(frozen=True)
class TriggerDefinition:
    type: str
    version: int
    label: str
    description: str = ""
    icon: str = "boxes"
    configuration_schema: dict[str, object] | None = None


_NODES: dict[str, NodeHandler] = {}
_TRIGGERS: dict[str, TriggerAdapter] = {}
_NODE_DEFINITIONS: dict[str, NodeDefinition] = {}
_TRIGGER_DEFINITIONS: dict[str, TriggerDefinition] = {}


def register_node(
    name: str,
    handler: NodeHandler,
    definition: NodeDefinition | None = None,
    replace: bool = False,
) -> None:
    if not name:
        raise ValueError("node_invalid: node name must be non-empty")
    resolved = definition or NodeDefinition(
        type=name,
        version=1,
        label=name,
        category="custom",
    )
    if resolved.type != name:
        raise ValueError("node_invalid: definition type must match registry name")
    if not replace and name in _NODES:
        raise ValueError(f"node_duplicate: {name}")
    _NODES[name] = handler
    _NODE_DEFINITIONS[name] = resolved


def get_node(name: str) -> NodeHandler:
    try:
        return _NODES[name]
    except KeyError:
        raise KeyError(f"node_unknown: {name}") from None


def get_node_definition(name: str) -> NodeDefinition:
    try:
        return _NODE_DEFINITIONS[name]
    except KeyError:
        raise KeyError(f"node_unknown: {name}") from None


def validate_node_config(name: str, config: dict[str, object]) -> dict[str, object]:
    """Normaliza la config de un nodo, o lanza si el tipo no existe.

    La verificación vive en la clase (`config_verify_payload`), no aquí. Un
    handler que solo cumpla el `NodeHandler` —un doble de test, un nodo de
    antes de este contrato— no la tiene, y para uno sin schema declarado lo
    correcto es aceptar la config tal cual."""
    handler = get_node(name)
    verify = getattr(handler, "config_verify_payload", None)
    if verify is None:
        return dict(config)
    report = verify(config)
    if not report.valid:
        raise ValueError(f"node_config_invalid: {name}: {report.fields}")
    return cast("dict[str, object]", report.config)


def validate_node_config_template(name: str, config: dict[str, object]) -> dict[str, object]:
    """Validate a draft config, deferring value types wrapped as expressions."""
    try:
        validate_expression_templates(config)
    except ExpressionError as exc:
        raise ValueError(f"expression_invalid: {exc}") from exc
    if _contains_expression(config):
        return dict(config)
    return validate_node_config(name, config)


def resolve_handler(name: str) -> ConfigurableMixin:
    """El componente de un tipo, sea nodo o trigger.

    El inspector trata a los catorce igual, así que el lookup también: antes
    un trigger recibía un 404 «nodo desconocido» de un formulario que sí
    existía."""
    if name in _NODES:
        return cast("ConfigurableMixin", _NODES[name])
    if name in _TRIGGERS:
        return cast("ConfigurableMixin", _TRIGGERS[name])
    raise KeyError(f"node_unknown: {name}")


def list_nodes() -> list[str]:
    return sorted(_NODES)


def node_definitions() -> list[NodeDefinition]:
    return [_NODE_DEFINITIONS[name] for name in sorted(_NODE_DEFINITIONS)]


def register_trigger(
    name: str,
    adapter: TriggerAdapter,
    definition: TriggerDefinition | None = None,
) -> None:
    if not name:
        raise ValueError("trigger_invalid: trigger name must be non-empty")
    resolved = definition or TriggerDefinition(type=name, version=1, label=name)
    if resolved.type != name:
        raise ValueError("trigger_invalid: definition type must match registry name")
    _TRIGGERS[name] = adapter
    _TRIGGER_DEFINITIONS[name] = resolved


def get_trigger(name: str) -> TriggerAdapter:
    try:
        return _TRIGGERS[name]
    except KeyError:
        raise KeyError(f"trigger_unknown: {name}") from None


def get_trigger_definition(name: str) -> TriggerDefinition:
    try:
        return _TRIGGER_DEFINITIONS[name]
    except KeyError:
        raise KeyError(f"trigger_unknown: {name}") from None


def validate_trigger_config(name: str, config: dict[str, object]) -> dict[str, object]:
    handler = get_trigger(name)
    verify = getattr(handler, "config_verify_payload", None)
    if verify is None:
        return dict(config)
    report = verify(config)
    if not report.valid:
        raise ValueError(f"trigger_config_invalid: {name}: {report.fields}")
    return cast("dict[str, object]", report.config)


def validate_trigger_config_template(name: str, config: dict[str, object]) -> dict[str, object]:
    try:
        validate_expression_templates(config)
    except ExpressionError as exc:
        raise ValueError(f"expression_invalid: {exc}") from exc
    if _contains_expression(config):
        return dict(config)
    return validate_trigger_config(name, config)


def _contains_expression(value: object) -> bool:
    if isinstance(value, dict):
        expression = cast(dict[str, object], value).get("$expression")
        if set(value) == {"$expression"} and isinstance(expression, str):
            return True
        return any(_contains_expression(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_expression(item) for item in value)
    return False


def list_triggers() -> list[str]:
    return sorted(_TRIGGERS)


def trigger_definitions() -> list[TriggerDefinition]:
    return [_TRIGGER_DEFINITIONS[name] for name in sorted(_TRIGGER_DEFINITIONS)]


def clear() -> None:
    _NODES.clear()
    _TRIGGERS.clear()
    _NODE_DEFINITIONS.clear()
    _TRIGGER_DEFINITIONS.clear()


__all__ = [
    "NodeDefinition",
    "TriggerDefinition",
    "get_node",
    "get_node_definition",
    "get_trigger",
    "get_trigger_definition",
    "list_nodes",
    "list_triggers",
    "node_definitions",
    "register_node",
    "register_trigger",
    "resolve_handler",
    "trigger_definitions",
    "validate_node_config",
    "validate_node_config_template",
    "validate_trigger_config",
    "validate_trigger_config_template",
    "clear",
]
