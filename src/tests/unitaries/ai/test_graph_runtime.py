"""Runtime de operaciones sobre LangGraph.

El grafo es síncrono por petición, sin checkpoint durable y sin cola. La
herramientas permitidas son las de la operación, y una herramienta no
permitida no se ejecuta.
"""

from unittest.mock import AsyncMock

import pytest

from src.modules.ai.commands.services import IntentResolver
from src.modules.ai.errors import ClarificationRequiredError, OperationTimeoutError
from src.modules.ai.graph.schemas import OperationState
from src.modules.ai.graph.services import OperationRuntime
from src.modules.ai.providers.contracts import ClassifierResult, Source
from src.modules.ai.tools.schemas import ToolCall, ToolRegistry, ToolSpec


def registry() -> ToolRegistry:
    return ToolRegistry(
        [
            ToolSpec(
                name="read_document",
                description="Lee un documento.",
                parameters={"path": "string"},
                required=("path",),
                handler=lambda **kwargs: {"content": f"contenido de {kwargs['path']}"},
            )
        ]
    )


def state(instruction: str = "$[workspace] que hay") -> OperationState:
    return OperationState(
        operation_id="op-1",
        workspace_id=7,
        user_id=1,
        instruction=instruction,
        language="es",
    )


class TestGraphExecution:
    @pytest.mark.asyncio
    async def test_an_explicit_command_drives_the_operation(self):
        classifier = AsyncMock()
        classifier.classify = AsyncMock(
            return_value=ClassifierResult(action="find", confidence=0.9)
        )
        runtime = OperationRuntime(
            intent_resolver=IntentResolver(classifier, min_confidence=0.6),
            tool_registry=registry(),
            synthesis_provider=None,
        )

        result = await runtime.run(state())

        assert result.intent == "workspace"
        classifier.classify.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_allowed_tools_of_the_operation_are_the_only_ones(self):
        runtime = OperationRuntime(
            intent_resolver=IntentResolver(None),
            tool_registry=registry(),
            synthesis_provider=None,
            tool_selector=AsyncMock(
                return_value=[ToolCall(name="read_document", arguments={"path": "a.md"})]
            ),
        )

        result = await runtime.run(state())

        assert [result.name for result in result.tool_results] == ["read_document"]
        assert result.tool_results[0].ok is True

    @pytest.mark.asyncio
    async def test_a_tool_outside_the_list_is_not_executed(self):
        runtime = OperationRuntime(
            intent_resolver=IntentResolver(None),
            tool_registry=registry(),
            synthesis_provider=None,
            tool_selector=AsyncMock(
                return_value=[ToolCall(name="run_shell", arguments={})]
            ),
        )

        result = await runtime.run(state())

        assert result.tool_results[0].ok is False
        assert result.tool_results[0].error_code == "TOOL_NOT_ALLOWED"

    @pytest.mark.asyncio
    async def test_without_a_synthesis_provider_there_is_no_invented_answer(self):
        runtime = OperationRuntime(
            intent_resolver=IntentResolver(None),
            tool_registry=registry(),
            synthesis_provider=None,
        )

        result = await runtime.run(state())

        assert result.answer is None
        assert "PROVIDER_UNAVAILABLE" in result.reason_codes

    @pytest.mark.asyncio
    async def test_the_context_loader_feeds_the_state(self):
        loader = AsyncMock(
            return_value=[
                Source(
                    reference="src-1",
                    path="reports/daily.md",
                    commit="abc",
                    excerpt="texto",
                )
            ]
        )
        runtime = OperationRuntime(
            intent_resolver=IntentResolver(None),
            tool_registry=registry(),
            synthesis_provider=None,
            context_loader=loader,
        )

        result = await runtime.run(state())

        assert [source.reference for source in result.context] == ["src-1"]

    @pytest.mark.asyncio
    async def test_an_ambiguous_request_asks_for_a_choice(self):
        classifier = AsyncMock()
        classifier.classify = AsyncMock(
            return_value=ClassifierResult(action="find", confidence=0.1)
        )
        runtime = OperationRuntime(
            intent_resolver=IntentResolver(classifier, min_confidence=0.6),
            tool_registry=registry(),
            synthesis_provider=None,
        )

        with pytest.raises(ClarificationRequiredError):
            await runtime.run(state("algo ambiguo"))


class TestAuditPayload:
    def test_the_payload_carries_the_identity_and_the_outcome(self):
        payload = state().audit_payload()

        assert payload["operation_id"] == "op-1"
        assert payload["workspace_id"] == 7
        assert payload["user_id"] == 1
        assert "actor_profile_id" in payload
        assert "session_id" in payload
        assert "decision" in payload
        assert "reason_codes" in payload

    def test_the_payload_never_contains_the_reasoning(self):
        payload = state().audit_payload()

        serialized = str(payload).lower()
        assert "chain_of_thought" not in serialized
        assert "reasoning" not in serialized
        assert "thought" not in serialized
