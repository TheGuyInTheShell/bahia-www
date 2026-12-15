"""Detalle de operaciones con responsable y contenido autorizado."""

from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.message.schemas import MessageRead
from src.modules.workspaces.operation.schemas import OperationRead
from src.modules.workspaces.operation.services import OperationService
from src.modules.workspaces.session.schemas import ChatSessionRead


def make_service() -> OperationService:
    service = OperationService()
    service.OperationRepository = AsyncMock()
    service.MessageRepository = AsyncMock()
    service.ActorRepository = AsyncMock()
    service.SessionRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.AuthorizationService.resolve_capabilities.return_value = (["read"], None)
    titles = {30: "Ventas", 31: "Operaciones"}
    service.ActorRepository.get_actor_profile_title.side_effect = (
        lambda actor_id, **_: titles.get(actor_id)
    )
    return service


def operation() -> OperationRead:
    return OperationRead(
        id=8,
        workspace_id=7,
        actor_user_id=2,
        kind="message",
        status="completed",
        request_hash="hash",
        result_ref="message:5",
    )


def message() -> MessageRead:
    return MessageRead(
        id=5,
        workspace_id=7,
        session_id=20,
        sender_user_id=2,
        sender_actor_id=30,
        recipient_session_id=40,
        recipient_actor_id=31,
        body="Contenido privado",
        kind="request",
        status="persisted",
    )


@pytest.mark.asyncio
async def test_list_operations_includes_sender_and_recipient_actor_titles():
    service = make_service()
    service.OperationRepository.list_operations.return_value = [operation()]
    service.MessageRepository.get_message.return_value = message()

    operations, error = await service.list_operations(7, 1)

    assert error is None
    assert operations is not None
    assert operations[0].actor_title == "Ventas"
    assert operations[0].recipient_actor_title == "Operaciones"


@pytest.mark.asyncio
async def test_sender_can_open_message_content():
    service = make_service()
    service.OperationRepository.get_operation.return_value = operation()
    service.MessageRepository.get_message.return_value = message()

    detail, error = await service.get_operation(8, 2)

    assert error is None
    assert detail is not None
    assert detail.content == "Contenido privado"
    assert detail.can_view_content is True


@pytest.mark.asyncio
async def test_non_participant_sees_metadata_without_message_content():
    service = make_service()
    service.OperationRepository.get_operation.return_value = operation()
    service.MessageRepository.get_message.return_value = message()
    service.SessionRepository.get_session.return_value = ChatSessionRead(
        id=40,
        workspace_id=7,
        owner_user_id=3,
        actor_profile_id=31,
        kind="user",
        status="active",
    )

    detail, error = await service.get_operation(8, 4)

    assert error is None
    assert detail is not None
    assert detail.content is None
    assert detail.can_view_content is False
    assert detail.actor_title == "Ventas"
