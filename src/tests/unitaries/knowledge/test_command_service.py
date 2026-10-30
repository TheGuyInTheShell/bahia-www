"""Refinamiento acotado del comando explícito antes de buscar."""

import pytest
from io import StringIO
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
