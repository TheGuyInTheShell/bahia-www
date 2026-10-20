"""Phase 5: triggers, handlers, integraciones y sandbox JavaScript."""

from __future__ import annotations

import asyncio
from typing import Any, cast
from unittest.mock import Mock

import httpx
import pytest

from src.addons.automations.domain.types import JsonObject, NodeEnvelope
from src.addons.automations.runtime.contracts import NodeContext, NodeResult, PublishedVersion
from src.addons.automations.runtime.javascript import (
    JavascriptExecutionError,
    NodeJavascriptRunner,
)
from src.addons.automations.nodes.decision import DecisionNode
from src.addons.automations.nodes.delay import DelayNode
from src.addons.automations.nodes.filter_transform import FilterTransformNode
from src.addons.automations.nodes.finish import FinishNode
from src.addons.automations.nodes.http import HttpRequestNode
from src.addons.automations.nodes.javascript import JavascriptNode
from src.addons.automations.nodes.loop import LoopNode
from src.addons.automations.nodes.merge import MergeNode
from src.addons.automations.nodes.retry import RetryNode
from src.addons.automations.nodes.telegram import TelegramNode
from src.addons.automations.tests.conftest import register_builtins
from src.addons.automations.triggers.base import TriggerNormalizationError
from src.addons.automations.triggers.chat import ChatTrigger
from src.addons.automations.triggers.cron import CronTrigger
from src.addons.automations.triggers.manual import ManualTrigger
from src.addons.automations.triggers.webhook import WebhookTrigger


def context(
    config: dict[str, object] | None = None,
    allowed_ports: list[str] | None = None,
    execution_id: str = "exec-1",
) -> NodeContext:
    return NodeContext(
        config=cast(JsonObject, config or {}),
        mode="test",
        automation_id="automation-1",
        version_id="version-1",
        execution_id=execution_id,
        allowed_ports=allowed_ports or ["output", "error"],
    )


def envelope(data: list[dict[str, Any]], error: str | None = None) -> NodeEnvelope:
    return {"data": data, "error": error}


@pytest.mark.asyncio
async def test_triggers_normalize_manual_chat_cron_and_webhook() -> None:
    manual = await ManualTrigger().normalize({"event_id": "m-1", "data": [{"x": 1}]})
    assert manual == {"event_key": "m-1", "envelope": envelope([{"x": 1}])}

    chat = await ChatTrigger().normalize(
        {"message_id": 42, "chat_id": "c-1", "text": "hello"}
    )
    assert chat["event_key"] == "42"
    assert chat["envelope"]["data"] == [{"chat_id": "c-1", "message_id": 42, "text": "hello"}]

    cron = await CronTrigger().normalize({"scheduled_at": "2026-09-25T12:00:00Z"})
    assert cron["event_key"] == "2026-09-25T12:00:00Z"

    webhook = await WebhookTrigger().normalize({"id": "w-1", "payload": {"ok": True}})
    assert webhook["event_key"] == "w-1"
    assert webhook["envelope"]["data"] == [{"id": "w-1", "payload": {"ok": True}}]


@pytest.mark.asyncio
async def test_trigger_rejects_invalid_webhook_signature() -> None:
    trigger = WebhookTrigger(signature_validator=lambda event: False)
    with pytest.raises(TriggerNormalizationError, match="signature"):
        await trigger.normalize({"id": "w-1", "signature": "bad"})


@pytest.mark.asyncio
async def test_trigger_uses_stable_fingerprint_without_event_id() -> None:
    first = await ManualTrigger().normalize({"value": 3})
    second = await ManualTrigger().normalize({"value": 3})
    assert first["event_key"] == second["event_key"]
    assert first["event_key"]


@pytest.mark.asyncio
async def test_cron_trigger_registers_and_removes_provider_job() -> None:
    provider = Mock()
    fired: list[JsonObject] = []

    async def on_event(event: JsonObject) -> None:
        fired.append(event)

    trigger = CronTrigger(
        provider=provider,
        trigger="cron",
        trigger_kwargs={"minute": "*/5"},
        on_event=on_event,
    )
    version = PublishedVersion(automation_id="a1", version_id="v1", revision=1)

    await trigger.subscribe(version)
    provider.add_job.assert_called_once()
    assert provider.add_job.call_args.args[1] == "cron"
    assert provider.add_job.call_args.kwargs["job_id"] == "automation:a1:v1"
    assert provider.add_job.call_args.kwargs["minute"] == "*/5"

    await provider.add_job.call_args.args[0]()
    assert fired == [{"trigger": "cron"}]

    await trigger.unsubscribe(version)
    provider.remove_job.assert_called_once_with("automation:a1:v1")


@pytest.mark.asyncio
async def test_cron_trigger_without_provider_only_normalizes() -> None:
    trigger = CronTrigger()
    await trigger.subscribe(PublishedVersion(automation_id="a1", version_id="v1", revision=1))
    result = await trigger.normalize({"scheduled_at": "2026-09-25T12:00:00Z"})
    assert result["event_key"] == "2026-09-25T12:00:00Z"


@pytest.mark.asyncio
async def test_finish_and_decision_first_match() -> None:
    finish = await FinishNode().execute(context(), envelope([{"value": 1}]))
    assert finish["handled"] is True
    assert finish["selected_ports"] == []

    decision = await DecisionNode().execute(
        context({"rules": [{"when": "data[0].value > 2", "port": "high"}], "else_port": "low"}),
        envelope([{"value": 3}]),
    )
    assert decision["selected_ports"] == ["high"]


@pytest.mark.asyncio
async def test_error_output_is_selected_only_when_allowed() -> None:
    handler = DecisionNode()
    result = await handler.execute(
        context({"rules": [{"when": "unsupported", "port": "yes"}]}, ["output", "error"]),
        envelope([{"value": 1}]),
    )
    assert result["selected_ports"] == ["error"]
    assert result["error_type"] == "node"
    assert result["envelope"]["error"]

    blocked = await handler.execute(
        context({"rules": [{"when": "unsupported", "port": "yes"}]}, ["output"]),
        envelope([{"value": 1}]),
    )
    assert blocked["selected_ports"] == []
    assert blocked["handled"] is False


@pytest.mark.asyncio
async def test_delay_retry_loop_merge_and_filter() -> None:
    delayed = await DelayNode().execute(context({"seconds": 0}), envelope([{"x": 1}]))
    assert delayed["selected_ports"] == ["output"]

    attempts = 0

    async def operation(_context: NodeContext, value: NodeEnvelope) -> NodeResult:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return NodeResult(envelope=envelope(value["data"], "temporary"), selected_ports=["error"], error_type="node", handled=True)
        return NodeResult(envelope=envelope(value["data"]), selected_ports=["success"], error_type=None, handled=True)

    retried = await RetryNode(operation, sleep=lambda _: asyncio.sleep(0)).execute(
        context({"max_attempts": 3, "backoff_seconds": 0}), envelope([{"x": 1}])
    )
    assert attempts == 3
    assert retried["selected_ports"] == ["success"]

    looped = await LoopNode().execute(
        context({"max_iterations": 2}), envelope([{"i": 1}, {"i": 2}, {"i": 3}])
    )
    assert looped["selected_ports"] == ["limit"]
    assert looped["envelope"]["data"] == [{"i": 1}, {"i": 2}]

    merge = MergeNode()
    first = await merge.execute(
        context({"branches": ["left", "right"], "branch": "left"}),
        envelope([{"side": "left"}]),
    )
    second = await merge.execute(
        context({"branches": ["left", "right"], "branch": "right"}),
        envelope([{"side": "right"}]),
    )
    assert first["selected_ports"] == []
    assert second["selected_ports"] == ["merged"]
    assert len(second["envelope"]["data"]) == 2

    filtered = await FilterTransformNode().execute(
        context({"operations": [{"op": "keep", "field": "id"}, {"op": "set", "field": "ok", "value": True}]}),
        envelope([{"id": "1", "secret": "x"}]),
    )
    assert filtered["envelope"]["data"] == [{"id": "1", "ok": True}]


@pytest.mark.asyncio
async def test_loop_and_filter_propagate_error_policy() -> None:
    async def operation(_context: NodeContext, value: NodeEnvelope) -> NodeResult:
        return NodeResult(envelope=NodeEnvelope(data=value["data"], error="failed"), selected_ports=["error"], error_type="node", handled=True)

    looped = await LoopNode(operation).execute(
        context({"max_iterations": 2}, ["output"]), envelope([{"x": 1}])
    )
    assert looped["selected_ports"] == []
    assert looped["handled"] is False

    filtered = await FilterTransformNode().execute(
        context({}, ["output"]), envelope([{"x": 1}], "failed")
    )
    assert filtered["selected_ports"] == []
    assert filtered["error_type"] == "node"


@pytest.mark.asyncio
async def test_retry_exhausts_and_uses_error_output() -> None:
    async def operation(_context: NodeContext, value: NodeEnvelope) -> NodeResult:
        return NodeResult(envelope=envelope(value["data"], "temporary"), selected_ports=["error"], error_type="node", handled=True)

    result = await RetryNode(operation, sleep=lambda _: asyncio.sleep(0)).execute(
        context({"max_attempts": 2, "backoff_seconds": 0}), envelope([{"x": 1}])
    )
    assert result["selected_ports"] == ["error"]
    assert result["envelope"]["error"] == "temporary"


@pytest.mark.asyncio
async def test_http_request_uses_real_httpx_client_and_maps_response() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await HttpRequestNode(client).execute(
            context({"method": "POST", "url": "https://example.test/run", "body": {"x": 1}}),
            envelope([{"x": 1}]),
        )
    assert result["selected_ports"] == ["output"]
    assert result["envelope"]["data"][0]["status_code"] == 200
    assert seen[0].method == "POST"
    assert seen[0].headers["content-type"] == "application/json"


@pytest.mark.asyncio
async def test_http_request_maps_status_error_to_error_port() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="secret upstream detail")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await HttpRequestNode(client).execute(
            context({"url": "https://example.test/fail"}), envelope([])
        )
    assert result["selected_ports"] == ["error"]
    assert "secret" not in (result["envelope"]["error"] or "")


@pytest.mark.asyncio
async def test_http_request_does_not_call_out_when_input_has_error() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await HttpRequestNode(client).execute(
            context({"url": "https://example.test/skip"}, ["output"]),
            envelope([], "previous node failed"),
        )
    assert calls == []
    assert result["selected_ports"] == []
    assert result["handled"] is False


@pytest.mark.asyncio
async def test_telegram_node_calls_bot_api_without_exposing_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await TelegramNode(client, token="123:secret").execute(
            context({"chat_id": "chat-1"}), envelope([{"text": "hola"}])
        )
    assert result["selected_ports"] == ["output"]
    assert seen[0].url.path == "/bot123:secret/sendMessage"
    assert b"hola" in seen[0].content
    assert "secret" not in str(result["envelope"])


@pytest.mark.asyncio
async def test_telegram_uses_environment_token_and_rejects_non_object_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json=[])

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "env-token")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await TelegramNode(client).execute(
            context({"chat_id": "chat-1"}), envelope([{"text": "hola"}])
        )
    assert result["selected_ports"] == ["error"]
    assert seen == ["/botenv-token/sendMessage"]


@pytest.mark.asyncio
async def test_javascript_node_maps_code_error_to_error_type() -> None:
    class FakeRunner:
        async def run(
            self,
            code: str,
            envelope: NodeEnvelope,
            timeout_ms: int,
            max_output_bytes: int | None = None,
        ) -> NodeEnvelope:
            assert code == "return { data: [], error: 'bad' }"
            assert timeout_ms == 100
            return NodeEnvelope(data=[], error="bad")

    result = await JavascriptNode(FakeRunner()).execute(
        context({"code": "return { data: [], error: 'bad' }", "timeout_ms": 100, "max_output_bytes": 123}),
        envelope([{"x": 1}]),
    )
    assert result["selected_ports"] == ["error"]
    assert result["error_type"] == "code"


@pytest.mark.asyncio
async def test_javascript_node_passes_configured_output_limit() -> None:
    class FakeRunner:
        async def run(
            self,
            code: str,
            envelope: NodeEnvelope,
            timeout_ms: int,
            max_output_bytes: int | None = None,
        ) -> NodeEnvelope:
            assert max_output_bytes == 123
            return NodeEnvelope(data=[], error=None)

    result = await JavascriptNode(FakeRunner()).execute(
        context({"code": "return { data: [], error: null }", "max_output_bytes": 123}),
        envelope([]),
    )
    assert result["selected_ports"] == ["output"]


@pytest.mark.asyncio
async def test_node_javascript_runner_executes_real_sandbox() -> None:
    runner = NodeJavascriptRunner()
    result = await runner.run(
        "return { data: input.data.map(x => ({ value: x.value * 2 })), error: null }",
        envelope([{"value": 21}]),
        timeout_ms=500,
    )
    assert result == envelope([{"value": 42}])


@pytest.mark.asyncio
async def test_node_javascript_runner_times_out() -> None:
    with pytest.raises(JavascriptExecutionError, match="timeout"):
        await NodeJavascriptRunner().run("while (true) {}", envelope([]), timeout_ms=50)


@pytest.mark.asyncio
async def test_node_javascript_runner_hides_node_globals() -> None:
    runner = NodeJavascriptRunner()
    result = await runner.run(
        "return { data: [{ process: typeof process, require: typeof require,"
        " fetch: typeof fetch, input: typeof input }], error: null }",
        envelope([]),
        timeout_ms=500,
    )
    record = result["data"][0]
    assert record["process"] == "undefined"
    assert record["require"] == "undefined"
    assert record["fetch"] == "undefined"
    assert record["input"] == "object"


@pytest.mark.asyncio
async def test_node_javascript_runner_rejects_invalid_envelope() -> None:
    with pytest.raises(JavascriptExecutionError, match="invalid_envelope"):
        await NodeJavascriptRunner().run("return { data: 'nope', error: null }", envelope([]), timeout_ms=500)


@pytest.mark.asyncio
async def test_node_javascript_runner_enforces_output_limit() -> None:
    runner = NodeJavascriptRunner(max_output_bytes=32)
    with pytest.raises(JavascriptExecutionError, match="output_limit"):
        await runner.run(
            "return { data: [{ value: 'x'.repeat(500) }], error: null }",
            envelope([]),
            timeout_ms=500,
        )


def test_builtin_registries_cover_phase5_catalog() -> None:
    from src.addons.automations.runtime import registry

    registry.clear()
    register_builtins()
    assert {
        "telegram_send", "javascript", "http_request", "delay", "retry",
        "loop", "merge", "filter_transform", "decision", "finish",
    }.issubset(set(registry.list_nodes()))
    assert set(registry.list_triggers()) == {
        "manual", "chat", "cron", "webhook",
    }


def test_graph_accepts_dynamic_decision_and_merge_ports() -> None:
    from src.addons.automations.runtime.graph import AutomationGraph, GraphEdge, GraphNode, compile_graph
    from src.addons.automations.runtime import registry

    registry.clear()
    register_builtins()
    graph = AutomationGraph(
        schema_version=1,
        nodes=[
            GraphNode(id="start", type="manual", is_trigger=True),
            GraphNode(
                id="choose",
                type="decision",
                config={"rules": [{"when": "data[0].value > 1", "port": "high"}]},
            ),
            GraphNode(id="join", type="merge", config={"branches": ["left", "right"]}),
            GraphNode(id="done", type="finish"),
        ],
        edges=[
            GraphEdge(source="start", target="choose"),
            GraphEdge(source="choose", source_port="high", target="join", target_port="left"),
            GraphEdge(source="choose", source_port="low", target="join", target_port="right"),
            GraphEdge(source="join", source_port="merged", target="done"),
        ],
    )
    compiled = compile_graph(graph, require_trigger=True)
    assert compiled.outgoing["choose"] == ("join", "join")
