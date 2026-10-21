"""Mensajería dirigida.

Todos los miembros autorizados pueden dirigir mensajes a otros Actors,
incluido el reader: participar en una conversación no concede edición de
documentos ni promoción a Knowledge.

El historial tiene orden estable y paginación por cursor, y la idempotencia
devuelve el resultado original en lugar de repetir el efecto.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.modules.workspaces.actor.schemas import ActorProfileRead
from src.modules.workspaces.exceptions import CapabilityDeniedError
from src.modules.workspaces.message.exceptions import (
    MessageTooLargeError,
    RecipientNotFoundError,
)
from src.modules.workspaces.message.schemas import MessageCreate, MessageRead
from src.modules.workspaces.message.services import MessageService
from src.modules.workspaces.operation.exceptions import IdempotencyKeyReusedError
from src.modules.workspaces.session.schemas import ChatSessionRead

WORKSPACE_ID = 7
SENDER_USER = 1
RECIPIENT_USER = 2


def actor_profile(actor_id: int = 10, user_id: int = SENDER_USER) -> ActorProfileRead:
    return ActorProfileRead(
        id=actor_id,
        workspace_id=WORKSPACE_ID,
        user_id=user_id,
        title="Analista",
        knowledge_description="Contexto",
        entry_requirements="Requisitos",
    )


def session(session_id: int = 100) -> ChatSessionRead:
    return ChatSessionRead(
        id=session_id,
        workspace_id=WORKSPACE_ID,
        owner_user_id=SENDER_USER,
        actor_profile_id=10,
        kind="user",
        status="active",
    )


def stored_message(message_id: int = 500) -> MessageRead:
    return MessageRead(
        id=message_id,
        workspace_id=WORKSPACE_ID,
        session_id=100,
        sender_user_id=SENDER_USER,
        sender_actor_id=10,
        recipient_session_id=200,
        recipient_actor_id=20,
        correlation_id=None,
        operation_id=None,
        body="hola",
        kind="request",
        status="persisted",
    )


def build_service() -> MessageService:
    service = MessageService()
    service.MessageRepository = AsyncMock()
    service.SessionRepository = AsyncMock()
    service.ActorRepository = AsyncMock()
    service.OperationRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.SessionService = AsyncMock()
    service.OperationService = AsyncMock()
    service.AuthorizationService.resolve_capabilities = AsyncMock(
        return_value=(["read"], None)
    )
    service.SessionService.require_participant_session = AsyncMock(
        return_value=(session(), None)
    )
    service.ActorRepository.get_actor_profile = AsyncMock(
        return_value=actor_profile()
    )
    service.ActorRepository.get_actor_profile_by_id = AsyncMock(
        return_value=actor_profile(actor_id=20, user_id=RECIPIENT_USER)
    )
    service.SessionRepository.list_sessions = AsyncMock(
        return_value=[
            ChatSessionRead(
                id=200,
                workspace_id=WORKSPACE_ID,
                owner_user_id=RECIPIENT_USER,
                actor_profile_id=20,
                kind="user",
                status="active",
            )
        ]
    )
    service.MessageRepository.create_message = AsyncMock(return_value=stored_message())
    return service


def payload(text: str = "hola", recipient_actor_id: int = 20) -> MessageCreate:
    return MessageCreate(recipient_actor_id=recipient_actor_id, text=text)


class TestSendMessage:
    @pytest.mark.asyncio
    async def test_reader_can_send_a_message(self):
        service = build_service()

        with patch(
            "src.modules.workspaces.message.services.publish_workspace_event"
        ) as publish:
            result, error = await service.send_message(
                WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
            )

        assert error is None
        assert result.body == "hola"
        publish.assert_called_once()

    @pytest.mark.asyncio
    async def test_message_over_the_limit_is_rejected_without_truncation(self):
        service = build_service()

        result, error = await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(text="x" * 50),
            max_chars=10,
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, MessageTooLargeError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_recipient_outside_the_workspace_is_not_revealed(self):
        service = build_service()
        service.ActorRepository.get_actor_profile_by_id = AsyncMock(return_value=None)

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(recipient_actor_id=999), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_non_member_cannot_send(self):
        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_message_is_persisted_before_the_event_is_published(self):
        service = build_service()
        order: list[str] = []

        async def create_message(*args, **kwargs):
            order.append("persist")
            return stored_message()

        def publish(*args, **kwargs):
            order.append("publish")

        service.MessageRepository.create_message = AsyncMock(side_effect=create_message)

        with patch(
            "src.modules.workspaces.message.services.publish_workspace_event",
            side_effect=publish,
        ):
            await service.send_message(
                WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
            )

        assert order == ["persist", "publish"]


class TestIdempotency:
    @pytest.mark.asyncio
    async def test_repeated_key_returns_the_original_message(self):
        """Un reintento devuelve el mensaje guardado, no uno nuevo."""
        from src.modules.workspaces.operation.services import OperationOutcome

        service = build_service()
        service.OperationService.replay_or_create = AsyncMock(
            return_value=(
                OperationOutcome(
                    operation=AsyncMock(result_ref="message:500"),
                    replay=True,
                ),
                None,
            )
        )
        service.MessageRepository.get_message = AsyncMock(
            return_value=stored_message(500)
        )

        result, error = await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(),
            idempotency_key="clave-1",
            db=AsyncMock(),
        )

        assert error is None
        assert result.id == 500
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_new_operation_does_not_look_for_a_stored_message(self):
        """Una operacion nueva no busca un mensaje que todavia no existe.

        Regresion: la comprobacion de reintento miraba si el resultado de
        la operacion era ``None`` en vez de mirar si era un reintento, y
        acababa buscando un mensaje con identificador nulo.
        """
        from src.modules.workspaces.operation.services import OperationOutcome

        service = build_service()
        service.OperationService.replay_or_create = AsyncMock(
            return_value=(
                OperationOutcome(operation=AsyncMock(result_ref=None), replay=False),
                None,
            )
        )
        service.MessageRepository.get_message = AsyncMock()

        result, error = await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(),
            idempotency_key="clave-2",
            db=AsyncMock(),
        )

        assert error is None
        assert result is not None
        service.MessageRepository.get_message.assert_not_called()
        service.MessageRepository.create_message.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_the_fingerprint_does_not_depend_on_the_implicit_session(self):
        """Regresion: la sesion implicita se creaba antes de la huella.

        Un reintento creaba una sesion nueva, la huella cambiaba y la
        misma intencion se rechazaba como conflicto.
        """
        from src.modules.workspaces.operation.services import OperationOutcome

        service = build_service()
        captured: dict = {}

        async def replay_or_create(**kwargs):
            captured.update(kwargs)
            return (
                OperationOutcome(operation=AsyncMock(result_ref=None), replay=False),
                None,
            )

        service.OperationService.replay_or_create = replay_or_create

        await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(),
            idempotency_key="clave-3",
            db=AsyncMock(),
        )

        assert captured["request_payload"]["session_id"] is None
        assert captured["request_payload"]["text"] == "hola"
        assert captured["request_payload"]["recipient_actor_id"] == 20

    @pytest.mark.asyncio
    async def test_same_key_with_a_different_body_is_a_conflict(self):
        service = build_service()
        service.OperationService.replay_or_create = AsyncMock(
            return_value=(None, IdempotencyKeyReusedError())
        )

        result, error = await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(text="otro cuerpo"),
            idempotency_key="clave-1",
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, IdempotencyKeyReusedError)
        service.MessageRepository.create_message.assert_not_called()


class TestHistory:
    @pytest.mark.asyncio
    async def test_history_is_paginated_with_a_cursor(self):
        service = build_service()
        service.MessageRepository.list_messages = AsyncMock(
            return_value=[stored_message(500), stored_message(501)]
        )

        result, error = await service.list_messages(
            WORKSPACE_ID, SENDER_USER, session_id=100, limit=2, db=AsyncMock()
        )

        assert error is None
        assert result.next_cursor is not None

    @pytest.mark.asyncio
    async def test_history_of_a_foreign_session_is_denied(self):
        service = build_service()
        service.SessionService.require_participant_session = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.list_messages(
            WORKSPACE_ID, SENDER_USER, session_id=999, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.MessageRepository.list_messages.assert_not_called()
