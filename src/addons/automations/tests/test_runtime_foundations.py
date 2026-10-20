"""Runtime foundations Phase 3: registry, graph, states y worker."""

from __future__ import annotations

import asyncio
from typing import Any, cast
from uuid import uuid4

import pytest
from pydantic import BaseModel, ValidationError

from src.addons.automations.runtime.graph import (
    AutomationGraph,
    GraphEdge,
    GraphNode,
    GraphValidationError,
    compile_graph,
)
from src.addons.automations.runtime.queue import InMemoryExecutionQueue
from src.addons.automations.runtime.registry import (
    NodeDefinition,
    TriggerDefinition,
    get_node_definition,
    get_trigger_definition,
    register_node,
    register_trigger,
    validate_node_config,
)
from src.addons.automations.runtime.state_machine import (
    ExecutionStateMachine,
    InvalidStateTransition,
)
from src.addons.automations.runtime.worker import ExecutionWorker


class ConfigModel(BaseModel):
    retries: int = 1


class Handler:
    async def execute(self, context, envelope):
        return {"envelope": envelope, "selected_ports": ["output"], "error_type": None, "handled": False}


class Trigger:
    async def normalize(self, event):
        return {"event_key": "k", "envelope": {"data": [event], "error": None}}

    async def subscribe(self, version):
        return None

    async def unsubscribe(self, version):
        return None


@pytest.fixture(autouse=True)
def _clean_registry():
    from src.addons.automations.runtime import registry

    registry.clear()
    yield
    registry.clear()


def _register_finish() -> None:
    register_node(
        "finish",
        Handler(),
        NodeDefinition(
            type="finish",
            version=1,
            label="Finish",
            category="control",
            input_ports=("input",),
            output_ports=(),
        ),
    )


def test_registry_validates_configuration_and_exposes_metadata() -> None:
    """La verificación la hace la clase, no la definición.

    Antes la definición llevaba el modelo pydantic y el registry validaba
    contra él. Ahora el tipo declara su `config` y el registry solo pregunta a
    la clase, así que un handler sin ese contrato —un doble que solo cumple
    `NodeHandler`— acepta lo que le den."""
    from src.addons.automations.nodes.base import NodeBase

    class RetryNodeStub(NodeBase):
        type = "retry"
        label = "Retry"
        category = "flow"
        output_ports = ("success", "error")
        config = ConfigModel

        async def execute(self, context, envelope):  # pragma: no cover
            raise NotImplementedError

    retry = RetryNodeStub()
    register_node("retry", retry, retry.definition())

    assert get_node_definition("retry").label == "Retry"
    assert validate_node_config("retry", {"retries": 2}) == {"retries": 2}
    with pytest.raises(ValueError, match="node_config_invalid"):
        validate_node_config("retry", {"retries": "many"})


def test_a_handler_without_a_config_contract_keeps_working() -> None:
    """`NodeHandler` sigue siendo solo `execute`. Un handler que no hereda de
    `NodeBase` no tiene schema que verificar, y no inventar uno es más honesto
    que exigirle un modelo que no pidió."""
    register_node(
        "plain",
        Handler(),
        NodeDefinition(type="plain", version=1, label="Plain", category="custom"),
    )

    assert validate_node_config("plain", {"anything": True}) == {"anything": True}


def test_registry_exposes_trigger_metadata() -> None:
    register_trigger(
        "manual",
        cast(Any, Trigger()),
        TriggerDefinition(type="manual", version=1, label="Manual"),
    )
    assert get_trigger_definition("manual").label == "Manual"


def test_compile_graph_accepts_trigger_finish_and_rejects_unknown_nodes() -> None:
    _register_finish()
    register_trigger(
        "manual",
        cast(Any, Trigger()),
        TriggerDefinition(type="manual", version=1, label="Manual"),
    )
    graph = AutomationGraph(
        schema_version=1,
        nodes=[
            GraphNode(id="start", type="manual", is_trigger=True),
            GraphNode(id="done", type="finish"),
        ],
        edges=[GraphEdge(source="start", source_port="output", target="done")],
    )

    compiled = compile_graph(graph, require_trigger=True)
    assert compiled.start_nodes == ("start",)
    assert compiled.outgoing["start"] == ("done",)

    invalid = AutomationGraph(
        schema_version=1,
        nodes=[GraphNode(id="x", type="unknown")],
        edges=[],
    )
    with pytest.raises(GraphValidationError, match="node_unknown"):
        compile_graph(invalid, require_trigger=False)


def test_compile_graph_rejects_cycles_outside_loop() -> None:
    for node_type in ("a", "b"):
        register_node(
            node_type,
            Handler(),
            NodeDefinition(type=node_type, version=1, label=node_type, category="flow"),
        )
    graph = AutomationGraph(
        schema_version=1,
        nodes=[GraphNode(id="a", type="a"), GraphNode(id="b", type="b")],
        edges=[
            GraphEdge(source="a", target="b"),
            GraphEdge(source="b", target="a"),
        ],
    )
    with pytest.raises(GraphValidationError, match="cycle_detected"):
        compile_graph(graph, require_trigger=False)


def test_execution_state_machine_rejects_terminal_retransition() -> None:
    machine = ExecutionStateMachine()
    assert machine.transition("queued", "running") == "running"
    assert machine.transition("running", "completed") == "completed"
    with pytest.raises(InvalidStateTransition):
        machine.transition("completed", "running")


@pytest.mark.asyncio
async def test_worker_processes_and_acknowledges_queue_item() -> None:
    execution_id = uuid4()
    queue = InMemoryExecutionQueue()
    seen: list[object] = []

    async def run(value):
        seen.append(value)

    await queue.enqueue(execution_id)
    worker = ExecutionWorker(queue, run)
    await worker.start()
    for _ in range(20):
        if seen:
            break
        await asyncio.sleep(0.001)
    await worker.stop()

    assert seen == [execution_id]
    assert queue.inflight == 0
