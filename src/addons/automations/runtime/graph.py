"""Validación y compilación de grafos normalizados."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from src.addons.automations.domain.types import SCHEMA_VERSION
from src.addons.automations.runtime.registry import (
    get_node_definition,
    get_trigger_definition,
    validate_node_config_template,
    validate_trigger_config_template,
)


class GraphValidationError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


class GraphNode(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    config: dict[str, object] = Field(default_factory=dict)
    is_trigger: bool = False


class GraphEdge(BaseModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    source_port: str = "output"
    target_port: str = "input"


class AutomationGraph(BaseModel):
    schema_version: int = SCHEMA_VERSION
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


@dataclass(frozen=True)
class CompiledGraph:
    nodes: dict[str, GraphNode]
    outgoing: dict[str, tuple[str, ...]]
    incoming: dict[str, tuple[str, ...]]
    start_nodes: tuple[str, ...]
    # (source_id, source_port) -> target ids. Kept because the walk needs the
    # port, and dropping it here forces every consumer to re-derive it.
    port_targets: dict[tuple[str, str], tuple[str, ...]]

def _cycle(nodes: dict[str, GraphNode], outgoing: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    visiting: set[str] = set()
    visited: set[str] = set()
    path: list[str] = []

    def visit(node_id: str) -> tuple[str, ...]:
        if node_id in visiting:
            start = path.index(node_id)
            return tuple(path[start:] + [node_id])
        if node_id in visited:
            return ()
        visiting.add(node_id)
        path.append(node_id)
        for target in outgoing.get(node_id, ()):
            found = visit(target)
            if found:
                return found
        path.pop()
        visiting.remove(node_id)
        visited.add(node_id)
        return ()

    for node_id in nodes:
        found = visit(node_id)
        if found:
            return found
    return ()


def compile_graph(
    graph: AutomationGraph | object,
    require_trigger: bool = False,
    require_reachable: bool = False,
) -> CompiledGraph:
    if isinstance(graph, AutomationGraph):
        try:
            normalized = AutomationGraph.model_validate(graph.model_dump())
        except ValidationError as exc:
            raise GraphValidationError("graph_invalid", str(exc)) from exc
    else:
        try:
            normalized = AutomationGraph.model_validate(graph)
        except ValidationError as exc:
            raise GraphValidationError("graph_invalid", str(exc)) from exc

    if normalized.schema_version != SCHEMA_VERSION:
        raise GraphValidationError("version_not_supported", str(normalized.schema_version))

    nodes: dict[str, GraphNode] = {}
    for node in normalized.nodes:
        if node.id in nodes:
            raise GraphValidationError("node_duplicate", node.id)
        nodes[node.id] = node
        try:
            if node.is_trigger:
                get_trigger_definition(node.type)
                validate_trigger_config_template(node.type, node.config)
            else:
                get_node_definition(node.type)
                validate_node_config_template(node.type, node.config)
        except KeyError as exc:
            raise GraphValidationError(str(exc.args[0])) from exc
        except ValueError as exc:
            code, separator, detail = str(exc).partition(":")
            raise GraphValidationError(code, detail.strip() if separator else "") from exc
        except ValidationError as exc:
            raise GraphValidationError("node_config_invalid", f"{node.id}: {exc}") from exc

    triggers = tuple(node.id for node in normalized.nodes if node.is_trigger)
    if require_trigger and not triggers:
        raise GraphValidationError("trigger_missing")

    outgoing: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    incoming: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    port_targets: dict[tuple[str, str], list[str]] = {}
    seen_edges: set[tuple[str, str, str, str]] = set()
    for edge in normalized.edges:
        if edge.source not in nodes or edge.target not in nodes:
            raise GraphValidationError("edge_endpoint_unknown", f"{edge.source}->{edge.target}")
        edge_key = (edge.source, edge.source_port, edge.target, edge.target_port)
        if edge_key in seen_edges:
            raise GraphValidationError("edge_duplicate", str(edge_key))
        seen_edges.add(edge_key)
        source = nodes[edge.source]
        target = nodes[edge.target]
        if source.is_trigger:
            if edge.source_port != "output":
                raise GraphValidationError("port_unknown", edge.source_port)
        else:
            definition = get_node_definition(source.type)
            if edge.source_port not in definition.output_ports and not (
                definition.dynamic_output_ports
                or (definition.allow_error_output and edge.source_port == "error")
            ):
                raise GraphValidationError("port_unknown", edge.source_port)
        if not target.is_trigger:
            target_definition = get_node_definition(target.type)
            if edge.target_port not in target_definition.input_ports and not target_definition.dynamic_input_ports:
                raise GraphValidationError("port_unknown", edge.target_port)
        elif edge.target_port != "input":
            raise GraphValidationError("port_unknown", edge.target_port)
        outgoing[edge.source].append(edge.target)
        incoming[edge.target].append(edge.source)
        port_targets.setdefault((edge.source, edge.source_port), []).append(edge.target)

    cycle = _cycle(nodes, {key: tuple(value) for key, value in outgoing.items()})
    if cycle and any(nodes[node_id].type != "loop" for node_id in cycle):
        raise GraphValidationError("cycle_detected", " -> ".join(cycle))

    if require_reachable:
        reachable = set(triggers)
        pending = list(triggers)
        while pending:
            current = pending.pop()
            for target in outgoing[current]:
                if target not in reachable:
                    reachable.add(target)
                    pending.append(target)
        unreachable = tuple(node_id for node_id in nodes if node_id not in reachable)
        if unreachable:
            raise GraphValidationError("node_unreachable", ", ".join(unreachable))

    start_nodes = tuple(
        node.id for node in normalized.nodes
        if (node.is_trigger or not incoming[node.id])
    )
    return CompiledGraph(
        nodes=nodes,
        outgoing={key: tuple(value) for key, value in outgoing.items()},
        incoming={key: tuple(value) for key, value in incoming.items()},
        start_nodes=start_nodes,
        port_targets={key: tuple(value) for key, value in port_targets.items()},
    )


__all__ = [
    "AutomationGraph",
    "CompiledGraph",
    "GraphEdge",
    "GraphNode",
    "GraphValidationError",
    "compile_graph",
]
