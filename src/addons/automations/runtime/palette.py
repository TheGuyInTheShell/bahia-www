"""Read model del registry: metadata que consume la palette del editor."""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.addons.automations.runtime.registry import node_definitions, trigger_definitions


class NodeCapabilities(BaseModel):
    test: bool = True
    live: bool = True


class NodeTypeMetadata(BaseModel):
    type: str
    version: int
    label: str
    description: str
    category: str
    icon: str
    input_ports: tuple[str, ...]
    output_ports: tuple[str, ...]
    dynamic_input_ports: bool = False
    dynamic_output_ports: bool = False
    allow_error_output: bool = True
    configuration_schema: dict[str, object] | None = None
    capabilities: NodeCapabilities = Field(default_factory=NodeCapabilities)


class TriggerTypeMetadata(BaseModel):
    type: str
    version: int
    label: str
    description: str
    icon: str
    configuration_schema: dict[str, object] | None = None


def build_node_palette() -> list[NodeTypeMetadata]:
    """Lo que consume la palette del editor.

    El `configuration_schema` ya viene serializado en la definición: aquí solo
    se copia, y el documento que viaja por la API es exactamente el mismo que
    renderiza el formulario.

    **Not cached here, on purpose.** The registry is mutable — a custom node
    type registers at runtime — so a process-lifetime cache would serve a
    palette that is missing whatever was registered since the first call, and
    the cost being avoided is twenty Pydantic constructions. The endpoint
    caches the serialised response for five minutes instead, which is bounded
    staleness rather than permanent.
    """
    return [
        NodeTypeMetadata(
            type=definition.type,
            version=definition.version,
            label=definition.label,
            description=definition.description,
            category=definition.category,
            icon=definition.icon,
            input_ports=definition.input_ports,
            output_ports=definition.output_ports,
            dynamic_input_ports=definition.dynamic_input_ports,
            dynamic_output_ports=definition.dynamic_output_ports,
            allow_error_output=definition.allow_error_output,
            configuration_schema=definition.configuration_schema,
        )
        for definition in node_definitions()
    ]


def build_trigger_palette() -> list[TriggerTypeMetadata]:
    """Same reasoning as `build_node_palette`: rebuilt, and cached upstream."""
    return [
        TriggerTypeMetadata(
            type=definition.type,
            version=definition.version,
            label=definition.label,
            description=definition.description,
            icon=definition.icon,
            configuration_schema=definition.configuration_schema,
        )
        for definition in trigger_definitions()
    ]


__all__ = [
    "NodeCapabilities",
    "NodeTypeMetadata",
    "TriggerTypeMetadata",
    "build_node_palette",
    "build_trigger_palette",
]
