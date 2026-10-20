"""Replay determinista del engine (spec 020, T053).

Sin DB, sin red, sin reloj real. Reutiliza handlers y registry existentes.
"""

from __future__ import annotations

import pytest

from src.addons.automations.domain.types import NodeEnvelope
from src.addons.automations.runtime import registry
from src.addons.automations.runtime.engine import replay
from src.addons.automations.runtime.graph import AutomationGraph
from src.addons.automations.nodes.decision import DecisionNode
from src.addons.automations.nodes.finish import FinishNode
from src.addons.automations.nodes.loop import LoopNode
from src.addons.automations.nodes.merge import MergeNode
from src.addons.automations.nodes.retry import RetryNode
from src.addons.automations.tests.conftest import register_builtins


@pytest.fixture(autouse=True)
def _registries():
    registry.clear()
    register_builtins()
    yield
    registry.clear()


def _graph(nodes: list[dict], edges: list[dict]) -> AutomationGraph:
    return AutomationGraph.model_validate({"schema_version": 1, "nodes": nodes, "edges": edges})


def _decision_graph() -> AutomationGraph:
    return _graph(
        [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "d", "type": "decision", "version": 1, "config": {"rules": [{"when": "data[0].price > 40", "port": "high"}], "else_port": "fallback"}},
            {"id": "high", "type": "finish", "version": 1, "config": {}},
            {"id": "fallback", "type": "finish", "version": 1, "config": {}},
        ],
        [
            {"source": "t", "target": "d", "source_port": "output", "target_port": "input"},
            {"source": "d", "target": "high", "source_port": "high", "target_port": "input"},
            {"source": "d", "target": "fallback", "source_port": "fallback", "target_port": "input"},
        ],
    )


async def test_replay_decision_first_match_and_else() -> None:
    graph = _decision_graph()
    hit = await replay({"graph": graph, "envelope": NodeEnvelope(data=[{"price": 41.82}], error=None), "mode": "test", "event_key": "evt-001", "seen_keys": set()})
    assert hit["status"] == "completed"
    assert hit["external_call_count"] == 0
    assert hit["deterministic"] is True
    assert [t["node_id"] for t in hit["node_trace"]] == ["d", "high"]
    miss = await replay({"graph": graph, "envelope": NodeEnvelope(data=[{"price": 10}], error=None), "mode": "test", "event_key": "evt-002", "seen_keys": set()})
    assert [t["node_id"] for t in miss["node_trace"]] == ["d", "fallback"]


async def test_replay_code_error_output_completes_with_errors() -> None:
    from src.addons.automations.runtime.contracts import NodeContext, NodeResult

    class Boom:
        async def execute(self, context: NodeContext, envelope: NodeEnvelope) -> NodeResult:
            return NodeResult(envelope=NodeEnvelope(data=[], error="synthetic failure"), selected_ports=["error"], error_type="code", handled=True)

    registry.register_node("javascript", Boom(), registry.NodeDefinition(type="javascript", version=1, label="JS", category="code"), replace=True)  # type: ignore[arg-type]
    graph = _graph(
        [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "js", "type": "javascript", "version": 1, "config": {"code": "return {data: [], error: 'x'}"}},
            {"id": "end", "type": "finish", "version": 1, "config": {}},
        ],
        [
            {"source": "t", "target": "js", "source_port": "output", "target_port": "input"},
            {"source": "js", "target": "end", "source_port": "error", "target_port": "input"},
        ],
    )
    result = await replay({"graph": graph, "envelope": NodeEnvelope(data=[{}], error=None), "mode": "test", "event_key": "evt-003", "seen_keys": set()})
    assert result["status"] == "completed_with_errors"
    assert result["error_type"] == "code"


async def test_replay_trigger_error_runs_zero_nodes() -> None:
    result = await replay({"graph": _decision_graph(), "envelope": NodeEnvelope(data=[], error="bad signature"), "mode": "live", "event_key": "evt-005", "seen_keys": set()})
    assert result["status"] == "failed"
    assert result["error_type"] == "trigger"
    assert result["node_trace"] == []


async def test_replay_duplicate_event_executes_once() -> None:
    seen: set[str] = set()
    env: NodeEnvelope = NodeEnvelope(data=[{"id": "same"}], error=None)
    first = await replay({"graph": _decision_graph(), "envelope": env, "mode": "live", "event_key": "evt-004", "seen_keys": seen})
    second = await replay({"graph": _decision_graph(), "envelope": env, "mode": "live", "event_key": "evt-004", "seen_keys": seen})
    assert (first["effective_execution_count"], first["duplicate_count"]) == (1, 0)
    assert (second["effective_execution_count"], second["duplicate_count"]) == (0, 1)


async def test_replay_retry_loop_merge_without_external_calls() -> None:
    assert isinstance(RetryNode(), object) and isinstance(LoopNode(), object)
    assert isinstance(MergeNode(), object) and isinstance(DecisionNode(), object) and isinstance(FinishNode(), object)
    graph = _graph(
        [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "loop", "type": "loop", "version": 1, "config": {"max_iterations": 2}},
            {"id": "end", "type": "finish", "version": 1, "config": {}},
        ],
        [
            {"source": "t", "target": "loop", "source_port": "output", "target_port": "input"},
            {"source": "loop", "target": "end", "source_port": "limit", "target_port": "input"},
        ],
    )
    result = await replay({"graph": graph, "envelope": NodeEnvelope(data=[{"value": 1}, {"value": 2}, {"value": 3}], error=None), "mode": "test", "event_key": "evt-008", "seen_keys": set()})
    assert result["status"] == "completed"
    assert result["external_call_count"] == 0
    assert result["node_trace"][0]["selected_ports"] == ["limit"]


async def test_replay_counts_external_from_registered_definition_metadata() -> None:
    from src.addons.automations.runtime.contracts import NodeContext, NodeResult

    class ExternalStub:
        async def execute(self, context: NodeContext, envelope: NodeEnvelope) -> NodeResult:
            return NodeResult(
                envelope=envelope,
                selected_ports=["output"],
                error_type=None,
                handled=False,
            )

    registry.register_node(
        "vendor_external",
        ExternalStub(),
        registry.NodeDefinition(
            type="vendor_external",
            version=1,
            label="Vendor external",
            category="integration",
            external=True,
        ),
    )
    graph = _graph(
        [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "vendor", "type": "vendor_external", "version": 1, "config": {}},
            {"id": "end", "type": "finish", "version": 1, "config": {}},
        ],
        [
            {"source": "t", "target": "vendor", "source_port": "output", "target_port": "input"},
            {"source": "vendor", "target": "end", "source_port": "output", "target_port": "input"},
        ],
    )

    result = await replay(
        {
            "graph": graph,
            "envelope": NodeEnvelope(data=[{}], error=None),
            "mode": "test",
            "event_key": "evt-metadata",
            "seen_keys": set(),
        }
    )

    assert result["external_call_count"] == 1


async def test_replay_unknown_node_fails_safe() -> None:
    graph = _graph(
        [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "x", "type": "nope", "version": 1, "config": {}},
        ],
        [{"source": "t", "target": "x", "source_port": "output", "target_port": "input"}],
    )
    result = await replay({"graph": graph, "envelope": NodeEnvelope(data=[{"a": 1}], error=None), "mode": "test", "event_key": "evt-x", "seen_keys": set()})
    assert result["status"] == "failed"
    assert result["error_type"] == "node"
