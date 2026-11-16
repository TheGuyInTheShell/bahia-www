"""Refinamiento acotado del comando explícito antes de buscar."""

import json
from io import StringIO
from unittest.mock import AsyncMock

import pytest
from loguru import logger

from src.modules.ai.errors import ProviderUnavailableError
from src.modules.knowledge.command.services import KnowledgeCommandService


class FakeRefiner:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def refine(self, content, problem, *, locale="", operation_id=""):
        self.calls.append((content, problem))
        if not self.outputs:
            raise AssertionError("The refiner was called more times than expected.")
        result = self.outputs.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.mark.asyncio
async def test_a_parseable_command_never_calls_the_refiner():
    refiner = FakeRefiner([])
    service = KnowledgeCommandService(refiner=refiner)

    resolution = await service.resolve("$[search]\n<query>prueba</query>\nplot!")

    assert resolution.command is not None
    assert resolution.command.query == "prueba"
    assert resolution.refined is False
    assert resolution.attempts == 0
    assert refiner.calls == []


@pytest.mark.asyncio
async def test_refines_an_unparseable_command_until_it_is_valid():
    refiner = FakeRefiner(["$[search]\n<query>prueba</query>"])
    service = KnowledgeCommandService(refiner=refiner)

    resolution = await service.resolve("$[search] prueba\nplot!")

    assert resolution.command is not None
    assert resolution.command.query == "prueba"
    assert resolution.refined is True
    assert resolution.attempts == 1
    assert "same line" in refiner.calls[0][1]


@pytest.mark.asyncio
async def test_reports_each_new_problem_to_the_next_attempt():
    refiner = FakeRefiner([
        "$[search]\n<query></query>",
        "$[search]\n<query>prueba</query>",
    ])
    service = KnowledgeCommandService(refiner=refiner)

    resolution = await service.resolve("$[search]\nplot!")

    assert resolution.command is not None
    assert resolution.attempts == 2
    assert refiner.calls[0][1] != refiner.calls[1][1]
    assert "empty" in refiner.calls[1][1]


@pytest.mark.asyncio
async def test_stops_after_the_bounded_attempts_without_searching():
    refiner = FakeRefiner(["$[search] desordenado"] * 10)
    service = KnowledgeCommandService(refiner=refiner)

    resolution = await service.resolve("$[search] prueba")

    assert resolution.command is None
    assert resolution.attempts == service.max_attempts
    assert resolution.message
    assert len(refiner.calls) == service.max_attempts


@pytest.mark.asyncio
async def test_an_unavailable_refiner_asks_to_configure_it_explicitly():
    refiner = FakeRefiner([ProviderUnavailableError("no model")])
    service = KnowledgeCommandService(refiner=refiner)

    resolution = await service.resolve("$[search] prueba", locale="es")

    assert resolution.command is None
    assert "modelo" in resolution.message.lower()
    assert resolution.attempts == 1


@pytest.mark.asyncio
async def test_refiner_failure_log_includes_stage_attempt_and_duration_without_input():
    private_query = "private-query-that-must-not-be-logged"
    refiner = FakeRefiner([ProviderUnavailableError("sensitive provider detail")])
    service = KnowledgeCommandService(refiner=refiner)
    sink = StringIO()
    sink_id = logger.add(sink, level="DEBUG", format="{message}")
    try:
        await service.resolve(f"$[find] {private_query}")
    finally:
        logger.remove(sink_id)

    output = sink.getvalue()
    assert "provider_call_failed" in output
    assert "attempt=1" in output
    assert "elapsed_ms=" in output
    assert private_query not in output
    assert "sensitive provider detail" not in output


@pytest.mark.asyncio
async def test_ignores_a_command_that_changes_the_explicit_mode():
    refiner = FakeRefiner(["$[find]\n<query>prueba</query>", "$[search]\n<query>prueba</query>"])
    service = KnowledgeCommandService(refiner=refiner)

    resolution = await service.resolve("$[search] prueba")

    assert resolution.command is not None
    assert resolution.command.mode == "search"
    assert resolution.attempts == 2


@pytest.mark.asyncio
async def test_trace_records_an_already_parseable_command(trace_run):
    service = KnowledgeCommandService(refiner=FakeRefiner([]))

    await service.resolve("$[search]\n<query>prueba</query>")

    assert [event["event"] for event in trace_run] == [
        "command.normalize.accepted"
    ]
    data = trace_run[0]["data"]
    assert data["mode"] == "search"
    assert data["query"] == "prueba"
    assert data["normalized"] is False
    assert data["attempts"] == 0


@pytest.mark.asyncio
async def test_trace_records_each_normalization_attempt_and_rejection(trace_run):
    refiner = FakeRefiner(
        [
            "$[find]\n<query>prueba</query>",
            "$[search]\n<query>prueba</query>",
        ]
    )
    service = KnowledgeCommandService(refiner=refiner)

    await service.resolve("$[search] prueba")

    assert [event["event"] for event in trace_run] == [
        "command.normalize.request",
        "command.normalize.response",
        "command.normalize.provider_output",
        "command.normalize.request",
        "command.normalize.response",
        "command.normalize.provider_output",
        "command.normalize.accepted",
    ]
    first_request = trace_run[0]["data"]
    assert first_request["content"] == "$[search] prueba"
    assert first_request["problem"]
    assert first_request["attempt"] == 1
    assert first_request["max_attempts"] == service.max_attempts
    assert trace_run[1]["data"]["content"] == "$[find]\n<query>prueba</query>"
    assert trace_run[1]["data"]["elapsed_ms"] >= 0
    assert trace_run[2]["data"]["accepted"] is False
    assert trace_run[2]["data"]["reason"] == "mode_changed"
    assert trace_run[5]["data"]["accepted"] is True
    assert trace_run[5]["data"]["query"] == "prueba"
    assert trace_run[6]["data"]["normalized"] is True
    assert trace_run[6]["data"]["attempts"] == 2


@pytest.mark.asyncio
async def test_trace_records_provider_failure_without_the_error_detail(trace_run):
    service = KnowledgeCommandService(
        refiner=FakeRefiner([ProviderUnavailableError("secret detail")])
    )

    await service.resolve("$[search] prueba")

    assert [event["event"] for event in trace_run] == [
        "command.normalize.request",
        "command.normalize.provider_failed",
    ]
    assert trace_run[1]["data"]["error_type"] == "ProviderUnavailableError"
    assert "secret detail" not in json.dumps(trace_run)


@pytest.mark.asyncio
async def test_trace_records_exhaustion_after_the_bounded_attempts(trace_run):
    service = KnowledgeCommandService(
        refiner=FakeRefiner(["$[search] desordenado"] * 10)
    )

    await service.resolve("$[search] prueba")

    assert trace_run[-1]["event"] == "command.normalize.exhausted"
    assert trace_run[-1]["data"]["attempts"] == service.max_attempts
    assert trace_run[-1]["data"]["message"]


@pytest.mark.asyncio
async def test_trace_records_an_unsupported_marker(trace_run):
    service = KnowledgeCommandService(refiner=FakeRefiner([]))

    await service.resolve("hola, sin comando")

    assert [event["event"] for event in trace_run] == [
        "command.normalize.rejected"
    ]
    assert trace_run[0]["data"]["reason"] == "unsupported_marker"
    assert trace_run[0]["data"]["message"]


@pytest.mark.asyncio
async def test_trace_records_the_full_prompts_sent_to_the_command_model(trace_run):
    from src.modules.ai.classifier.openrouter import (
        COMMAND_REFINER_SYSTEM_PROMPT,
        OpenRouterClassifierProvider,
    )

    content = '{"command":"$[search]\\n<query>prueba</query>"}'
    client = AsyncMock()
    client.chat.completions.create.return_value.choices = [
        AsyncMock(message=AsyncMock(content=content))
    ]
    provider = OpenRouterClassifierProvider(
        api_key="test-key", model="vendor/command", client=client
    )

    rewritten = await provider.refine(
        "$[search] prueba", "the query must be inside <query>", locale="es"
    )

    assert rewritten == "$[search]\n<query>prueba</query>"
    request = next(
        event
        for event in trace_run
        if event["event"] == "command.normalize.provider_request"
    )
    assert request["data"]["provider"] == "openrouter"
    assert request["data"]["model"] == "vendor/command"
    assert request["data"]["system_prompt"] == COMMAND_REFINER_SYSTEM_PROMPT
    assert '"reply": "$[search] prueba"' in request["data"]["user_prompt"]
    assert "the query must be inside <query>" in request["data"]["user_prompt"]
    response = next(
        event
        for event in trace_run
        if event["event"] == "command.normalize.provider_response"
    )
    assert response["data"]["content"] == content
    assert "test-key" not in json.dumps(trace_run)


@pytest.mark.asyncio
async def test_no_trace_events_without_a_bound_context(trace_events):
    service = KnowledgeCommandService(refiner=FakeRefiner([]))

    await service.resolve("$[search]\n<query>prueba</query>")

    assert trace_events == []
