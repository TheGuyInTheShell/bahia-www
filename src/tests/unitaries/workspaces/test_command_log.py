"""Log de comandos entrantes.

El registro dice **qué** se pidió y **cómo** terminó. No guarda el cuerpo
del mensaje ni el razonamiento del modelo.
"""

from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.command.constants import (
    COMMAND_ACCEPTED,
    COMMAND_PENDING,
    SOURCE_EXPLICIT,
    SOURCE_PENDING,
)
from src.modules.workspaces.command.schemas import CommandLogRead
from src.modules.workspaces.command.services import CommandLogService


def entry(**overrides) -> CommandLogRead:
    base = {
        "id": 1,
        "workspace_id": 7,
        "user_id": 1,
        "session_id": 100,
        "actor_profile_id": 10,
        "operation_id": None,
        "command": "search",
        "argument": None,
        "source": SOURCE_EXPLICIT,
        "status": COMMAND_ACCEPTED,
        "confidence": None,
        "reason_codes": [],
        "language": "es",
        "created_at": None,
    }
    base.update(overrides)
    return CommandLogRead(**base)


def build_service() -> CommandLogService:
    service = CommandLogService()
    service.CommandLogRepository = AsyncMock()
    service.CommandLogRepository.append = AsyncMock(return_value=entry())
    service.CommandLogRepository.update_entry = AsyncMock(
        return_value=entry(source="classified", command="find", confidence=0.9)
    )
    service.CommandLogRepository.list_entries = AsyncMock(return_value=[entry()])
    service.CommandLogRepository.count_entries = AsyncMock(return_value=1)
    return service


class TestRecordIngress:
    @pytest.mark.asyncio
    async def test_an_explicit_command_is_recorded_with_its_action(self):
        service = build_service()

        result, error = await service.record_ingress(
            user_id=1,
            instruction="busca los reports $[search]",
            workspace_id=7,
            db=AsyncMock(),
        )

        assert error is None
        recorded = service.CommandLogRepository.append.await_args.kwargs
        assert recorded["command"] == "search"
        assert recorded["source"] == SOURCE_EXPLICIT
        assert recorded["status"] == COMMAND_ACCEPTED

    @pytest.mark.asyncio
    async def test_the_actor_argument_of_the_command_is_recorded(self):
        service = build_service()

        await service.record_ingress(
            user_id=1, instruction="$[actor:Ana] responde", db=AsyncMock()
        )

        recorded = service.CommandLogRepository.append.await_args.kwargs
        assert recorded["command"] == "actor"
        assert recorded["argument"] == "Ana"

    @pytest.mark.asyncio
    async def test_a_request_without_a_command_stays_pending(self):
        service = build_service()

        await service.record_ingress(
            user_id=1, instruction="busca los reports", db=AsyncMock()
        )

        recorded = service.CommandLogRepository.append.await_args.kwargs
        assert recorded["command"] is None
        assert recorded["source"] == SOURCE_PENDING
        assert recorded["status"] == COMMAND_PENDING

    @pytest.mark.asyncio
    async def test_the_body_of_the_message_is_not_stored(self):
        """El log describe la acción, no el contenido de la conversación."""
        service = build_service()
        secret = "contenido privado de la persona"

        await service.record_ingress(
            user_id=1, instruction=f"$[search] {secret}", db=AsyncMock()
        )

        recorded = service.CommandLogRepository.append.await_args.kwargs
        assert secret not in str(recorded)

    @pytest.mark.asyncio
    async def test_the_language_travels_with_the_entry(self):
        service = build_service()

        await service.record_ingress(
            user_id=1, instruction="$[search]", language="es", db=AsyncMock()
        )

        recorded = service.CommandLogRepository.append.await_args.kwargs
        assert recorded["language"] == "es"


class TestRecordClassification:
    @pytest.mark.asyncio
    async def test_the_classified_action_updates_the_entry(self):
        service = build_service()

        result, error = await service.record_classification(
            entry_id=1, action="find", confidence=0.9, db=AsyncMock()
        )

        assert error is None
        updated = service.CommandLogRepository.update_entry.await_args.args[1]
        assert updated["command"] == "find"
        assert updated["source"] == "classified"
        assert updated["confidence"] == 0.9


class TestListEntries:
    @pytest.mark.asyncio
    async def test_the_page_carries_the_total(self):
        service = build_service()

        result, error = await service.list_entries(limit=10, offset=0, db=AsyncMock())

        assert error is None
        assert result.total == 1
        assert result.limit == 10
        assert len(result.items) == 1

    @pytest.mark.asyncio
    async def test_the_filters_reach_the_repository(self):
        service = build_service()

        await service.list_entries(
            workspace_id=7, command="search", status="accepted", db=AsyncMock()
        )

        filters = service.CommandLogRepository.list_entries.await_args.kwargs
        assert filters["workspace_id"] == 7
        assert filters["command"] == "search"
        assert filters["status"] == "accepted"
