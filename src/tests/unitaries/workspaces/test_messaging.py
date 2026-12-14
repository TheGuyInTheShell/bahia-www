"""Mensajería privada entre sesiones explícitas.

Un mensaje se dirige a una **sesión**, no a un Actor suelto. La sesión
emisora debe pertenecer al User autenticado y ambas sesiones deben estar
activas, conservar su Actor y seguir perteneciendo a miembros actuales del
Workspace. Nunca se crea una sesión implícita: sin una sesión explícita no
hay envío.

El historial solo muestra mensajes de las sesiones en las que participa el
User autenticado, tanto enviados como recibidos, incluso cuando la consulta
no fija una sesión.
"""

from datetime import datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.workspaces.actor.schemas import ActorProfileRead
from src.modules.workspaces.authorization.exceptions import ActorImpersonationError
from src.modules.workspaces.exceptions import CapabilityDeniedError
from src.modules.workspaces.membership.schemas import MembershipRead
from src.modules.workspaces.message.constants import MESSAGE_REQUEST, MESSAGE_RESPONSE
from src.modules.workspaces.message.exceptions import (
    MessageTooLargeError,
    RecipientNotFoundError,
)
from src.modules.workspaces.message.models import Message
from src.modules.workspaces.message.repository import MessageRepository
from src.modules.workspaces.message.schemas import MessageCreate, MessageRead
from src.modules.workspaces.message.services import MessageService
from src.modules.workspaces.operation.exceptions import IdempotencyKeyReusedError
from src.modules.workspaces.session.exceptions import (
    ActorRequiredError,
    SessionNotActiveError,
)
from src.modules.workspaces.session.schemas import ChatSessionRead

WORKSPACE_ID = 7
OTHER_WORKSPACE_ID = 8
SENDER_USER = 1
RECIPIENT_USER = 2

SENDER_SESSION = 100
SECOND_SENDER_SESSION = 101
RECIPIENT_SESSION = 200
UNRELATED_SESSION = 300

SENDER_ACTOR = 10
RECIPIENT_ACTOR = 20


def actor_profile(
    actor_id: int = SENDER_ACTOR, user_id: int = SENDER_USER
) -> ActorProfileRead:
    return ActorProfileRead(
        id=actor_id,
        workspace_id=WORKSPACE_ID,
        user_id=user_id,
        title="Analista",
        knowledge_description="Contexto",
        entry_requirements="Requisitos",
    )


def session(
    session_id: int = SENDER_SESSION,
    owner_user_id: int = SENDER_USER,
    actor_profile_id: int | None = SENDER_ACTOR,
    status: str = "active",
    workspace_id: int = WORKSPACE_ID,
) -> ChatSessionRead:
    return ChatSessionRead(
        id=session_id,
        workspace_id=workspace_id,
        owner_user_id=owner_user_id,
        actor_profile_id=actor_profile_id,
        kind="user",
        status=status,
    )


def membership(user_id: int = SENDER_USER, status: str = "active") -> MembershipRead:
    return MembershipRead(
        id=1,
        workspace_id=WORKSPACE_ID,
        user_id=user_id,
        capabilities=["read"],
        status=status,
    )


def stored_message(
    message_id: int = 500,
    session_id: int = SENDER_SESSION,
    recipient_session_id: int = RECIPIENT_SESSION,
    body: str = "hola",
    correlation_id: str | None = None,
    kind: str = MESSAGE_REQUEST,
) -> MessageRead:
    return MessageRead(
        id=message_id,
        workspace_id=WORKSPACE_ID,
        session_id=session_id,
        sender_user_id=SENDER_USER,
        sender_actor_id=SENDER_ACTOR,
        recipient_session_id=recipient_session_id,
        recipient_actor_id=RECIPIENT_ACTOR,
        correlation_id=correlation_id,
        operation_id=None,
        body=body,
        kind=kind,
        status="persisted",
    )


def build_service() -> MessageService:
    service = MessageService()
    service.MessageRepository = AsyncMock()
    service.SessionRepository = AsyncMock()
    service.MembershipRepository = AsyncMock()
    service.OperationRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.SessionService = AsyncMock()
    service.OperationService = AsyncMock()
    service.CommandLogService = AsyncMock()
    service.AuthorizationService.resolve_capabilities = AsyncMock(
        return_value=(["read"], None)
    )

    async def resolve_actor(actor_profile_id, user_id, workspace_id, db=None):
        return actor_profile(actor_profile_id, user_id), None

    service.AuthorizationService.require_actor_ownership = AsyncMock(
        side_effect=resolve_actor
    )
    service.MembershipRepository.get_membership = AsyncMock(
        side_effect=lambda workspace_id, user_id, db=None: (
            membership(user_id),
            None,
        )
    )
    service.SessionService.require_participant_session = AsyncMock(
        return_value=(session(), None)
    )
    service.SessionRepository.get_session = AsyncMock(
        return_value=session(
            RECIPIENT_SESSION, RECIPIENT_USER, RECIPIENT_ACTOR
        )
    )
    service.MessageRepository.create_message = AsyncMock(
        return_value=stored_message()
    )
    service.MessageRepository.list_messages = AsyncMock(return_value=[])
    service.MessageRepository.get_request_by_correlation = AsyncMock(
        return_value=None
    )
    return service


def payload(
    text: str = "hola",
    session_id: int = SENDER_SESSION,
    recipient_session_id: int = RECIPIENT_SESSION,
    correlation_id: str | None = None,
) -> MessageCreate:
    return MessageCreate(
        session_id=session_id,
        recipient_session_id=recipient_session_id,
        text=text,
        correlation_id=correlation_id,
    )


class TestMessageCreateContract:
    def test_both_sessions_are_required(self):
        with pytest.raises(ValidationError):
            MessageCreate.model_validate({"text": "hola"})

    def test_an_actor_id_alone_does_not_satisfy_the_contract(self):
        """El contrato ya no acepta un Actor suelto como destinatario."""
        with pytest.raises(ValidationError):
            MessageCreate.model_validate(
                {"recipient_actor_id": RECIPIENT_ACTOR, "text": "hola"}
            )

    def test_the_payload_carries_the_explicit_sessions(self):
        created = payload()

        assert created.session_id == SENDER_SESSION
        assert created.recipient_session_id == RECIPIENT_SESSION
        assert "recipient_actor_id" not in MessageCreate.model_fields
        assert "actor_profile_id" not in MessageCreate.model_fields


class TestSendMessage:
    @pytest.mark.asyncio
    async def test_the_message_is_addressed_by_explicit_sessions(self):
        service = build_service()

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert error is None
        assert result.body == "hola"
        assert service.MessageRepository.create_message.await_args is not None
        stored = service.MessageRepository.create_message.await_args.kwargs
        assert stored["session_id"] == SENDER_SESSION
        assert stored["recipient_session_id"] == RECIPIENT_SESSION
        assert stored["sender_actor_id"] == SENDER_ACTOR
        assert stored["recipient_actor_id"] == RECIPIENT_ACTOR
        assert stored["sender_user_id"] == SENDER_USER

    @pytest.mark.asyncio
    async def test_no_session_is_created_implicitly(self):
        service = build_service()
        service.SessionRepository.create_session = AsyncMock()

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert error is None
        service.SessionRepository.create_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_sender_session_must_be_owned(self):
        service = build_service()
        service.SessionService.require_participant_session = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        assert service.SessionService.require_participant_session.await_args is not None
        assert service.SessionService.require_participant_session.await_args.args == (
            WORKSPACE_ID,
            SENDER_USER,
            SENDER_SESSION,
        )
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_sender_session_without_an_actor_is_rejected(self):
        service = build_service()
        service.SessionService.require_participant_session = AsyncMock(
            return_value=(session(actor_profile_id=None), None)
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, ActorRequiredError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_inactive_sender_session_is_rejected(self):
        service = build_service()
        service.SessionService.require_participant_session = AsyncMock(
            return_value=(session(status="closed"), None)
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, SessionNotActiveError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_sender_membership_is_revalidated(self):
        """Una membresía revocada no envía aunque la sesión siga existiendo."""
        service = build_service()
        service.MembershipRepository.get_membership = AsyncMock(
            return_value=(membership(status="left"), None)
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_sender_session_actor_must_belong_to_the_sender(self):
        service = build_service()

        async def resolve_actor(actor_profile_id, user_id, workspace_id, db=None):
            if actor_profile_id == SENDER_ACTOR:
                return None, ActorImpersonationError()
            return actor_profile(actor_profile_id, user_id), None

        service.AuthorizationService.require_actor_ownership = AsyncMock(
            side_effect=resolve_actor
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, ActorImpersonationError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_recipient_session_must_be_in_the_workspace(self):
        service = build_service()
        service.SessionRepository.get_session = AsyncMock(return_value=None)

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_recipient_session_from_another_workspace_is_not_revealed(self):
        service = build_service()
        service.SessionRepository.get_session = AsyncMock(
            return_value=session(
                RECIPIENT_SESSION,
                RECIPIENT_USER,
                RECIPIENT_ACTOR,
                workspace_id=OTHER_WORKSPACE_ID,
            )
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_inactive_recipient_session_is_rejected(self):
        service = build_service()
        service.SessionRepository.get_session = AsyncMock(
            return_value=session(
                RECIPIENT_SESSION, RECIPIENT_USER, RECIPIENT_ACTOR, status="closed"
            )
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, SessionNotActiveError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_recipient_session_without_an_actor_is_rejected(self):
        service = build_service()
        service.SessionRepository.get_session = AsyncMock(
            return_value=session(
                RECIPIENT_SESSION, RECIPIENT_USER, actor_profile_id=None
            )
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, ActorRequiredError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_recipient_membership_is_revalidated(self):
        service = build_service()

        def find_membership(workspace_id, user_id, db=None):
            if user_id == RECIPIENT_USER:
                return membership(RECIPIENT_USER, status="left"), None
            return membership(user_id), None

        service.MembershipRepository.get_membership = AsyncMock(
            side_effect=find_membership
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        checked = [
            call.args[0:2]
            for call in service.MembershipRepository.get_membership.await_args_list
        ]
        assert (WORKSPACE_ID, RECIPIENT_USER) in checked
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_recipient_actor_must_belong_to_the_recipient(self):
        service = build_service()

        async def resolve_actor(actor_profile_id, user_id, workspace_id, db=None):
            if actor_profile_id == RECIPIENT_ACTOR:
                return None, ActorImpersonationError()
            return actor_profile(actor_profile_id, user_id), None

        service.AuthorizationService.require_actor_ownership = AsyncMock(
            side_effect=resolve_actor
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()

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

        service.MessageRepository.create_message = AsyncMock(
            side_effect=create_message
        )

        with patch(
            "src.modules.workspaces.message.services.publish_workspace_event",
            side_effect=publish,
        ):
            await service.send_message(
                WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
            )

        assert order == ["persist", "publish"]

    @pytest.mark.asyncio
    async def test_the_event_carries_both_sessions_and_the_persisted_body(self):
        service = build_service()

        with patch(
            "src.modules.workspaces.message.services.publish_workspace_event"
        ) as publish:
            await service.send_message(
                WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
            )

        event, workspace_id, data = publish.call_args.args
        assert event == "message.created"
        assert workspace_id == WORKSPACE_ID
        assert data["session_id"] == SENDER_SESSION
        assert data["recipient_session_id"] == RECIPIENT_SESSION
        assert data["message"]["body"] == "hola"
        assert data["message"]["sender_actor_id"] == SENDER_ACTOR
        assert data["message"]["recipient_actor_id"] == RECIPIENT_ACTOR


class TestCorrelation:
    """La solicitud abre la correlación y solo su destinatario puede responder."""

    @pytest.mark.asyncio
    async def test_an_initial_request_generates_and_persists_a_correlation_id(self):
        service = build_service()
        captured: dict = {}

        async def create_message(**kwargs):
            captured.update(kwargs)
            return stored_message(
                correlation_id=kwargs.get("correlation_id"),
                kind=kwargs.get("kind", MESSAGE_REQUEST),
            )

        service.MessageRepository.create_message = AsyncMock(
            side_effect=create_message
        )

        result, error = await service.send_message(
            WORKSPACE_ID, SENDER_USER, payload(), db=AsyncMock()
        )

        assert error is None
        assert captured.get("kind") == MESSAGE_REQUEST
        assert captured.get("correlation_id") is not None
        assert len(captured["correlation_id"]) <= 64
        UUID(captured["correlation_id"])
        assert result.correlation_id == captured["correlation_id"]
        service.MessageRepository.get_request_by_correlation.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_response_with_a_known_correlation_is_persisted_as_response(self):
        service = build_service()
        service.SessionService.require_participant_session = AsyncMock(
            return_value=(
                session(RECIPIENT_SESSION, RECIPIENT_USER, RECIPIENT_ACTOR),
                None,
            )
        )
        service.SessionRepository.get_session = AsyncMock(
            return_value=session(SENDER_SESSION, SENDER_USER, SENDER_ACTOR)
        )
        service.MessageRepository.get_request_by_correlation = AsyncMock(
            return_value=stored_message(
                session_id=SENDER_SESSION,
                recipient_session_id=RECIPIENT_SESSION,
                correlation_id="corr-1",
                kind=MESSAGE_REQUEST,
            )
        )
        captured: dict = {}

        async def create_message(**kwargs):
            captured.update(kwargs)
            return stored_message(
                session_id=kwargs["session_id"],
                recipient_session_id=kwargs["recipient_session_id"],
                correlation_id=kwargs.get("correlation_id"),
                kind=kwargs.get("kind", MESSAGE_REQUEST),
            )

        service.MessageRepository.create_message = AsyncMock(
            side_effect=create_message
        )

        result, error = await service.send_message(
            WORKSPACE_ID,
            RECIPIENT_USER,
            payload(
                text="respuesta",
                session_id=RECIPIENT_SESSION,
                recipient_session_id=SENDER_SESSION,
                correlation_id="corr-1",
            ),
            db=AsyncMock(),
        )

        assert error is None
        assert captured["kind"] == MESSAGE_RESPONSE
        assert captured["correlation_id"] == "corr-1"
        assert captured["session_id"] == RECIPIENT_SESSION
        assert captured["recipient_session_id"] == SENDER_SESSION
        assert result.kind == MESSAGE_RESPONSE
        assert result.correlation_id == "corr-1"
        assert service.MessageRepository.get_request_by_correlation.await_args is not None
        assert service.MessageRepository.get_request_by_correlation.await_args.args == (
            WORKSPACE_ID,
            "corr-1",
        )

    @pytest.mark.asyncio
    async def test_an_unknown_correlation_is_rejected_without_persisting(self):
        service = build_service()

        result, error = await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(correlation_id="desconocida"),
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_response_from_a_different_session_is_rejected(self):
        service = build_service()
        service.SessionService.require_participant_session = AsyncMock(
            return_value=(
                session(SECOND_SENDER_SESSION, SENDER_USER, SENDER_ACTOR),
                None,
            )
        )
        service.MessageRepository.get_request_by_correlation = AsyncMock(
            return_value=stored_message(
                session_id=SENDER_SESSION,
                recipient_session_id=RECIPIENT_SESSION,
                correlation_id="corr-1",
            )
        )

        result, error = await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(
                session_id=SECOND_SENDER_SESSION,
                recipient_session_id=SENDER_SESSION,
                correlation_id="corr-1",
            ),
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_response_to_a_different_recipient_is_rejected(self):
        service = build_service()
        service.SessionService.require_participant_session = AsyncMock(
            return_value=(
                session(RECIPIENT_SESSION, RECIPIENT_USER, RECIPIENT_ACTOR),
                None,
            )
        )
        service.SessionRepository.get_session = AsyncMock(
            return_value=session(UNRELATED_SESSION, SENDER_USER, SENDER_ACTOR)
        )
        service.MessageRepository.get_request_by_correlation = AsyncMock(
            return_value=stored_message(
                session_id=SENDER_SESSION,
                recipient_session_id=RECIPIENT_SESSION,
                correlation_id="corr-1",
            )
        )

        result, error = await service.send_message(
            WORKSPACE_ID,
            RECIPIENT_USER,
            payload(
                session_id=RECIPIENT_SESSION,
                recipient_session_id=UNRELATED_SESSION,
                correlation_id="corr-1",
            ),
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_self_response_is_rejected(self):
        service = build_service()
        service.MessageRepository.get_request_by_correlation = AsyncMock(
            return_value=stored_message(
                session_id=SENDER_SESSION,
                recipient_session_id=SENDER_SESSION,
                correlation_id="corr-1",
            )
        )

        result, error = await service.send_message(
            WORKSPACE_ID,
            SENDER_USER,
            payload(
                session_id=SENDER_SESSION,
                recipient_session_id=SENDER_SESSION,
                correlation_id="corr-1",
            ),
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, RecipientNotFoundError)
        service.MessageRepository.create_message.assert_not_called()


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
        """Una operacion nueva no busca un mensaje que todavia no existe."""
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
    async def test_the_fingerprint_uses_the_explicit_sessions(self):
        """Misma clave + mismas sesiones + mismo texto = mismo efecto."""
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

        assert captured["request_payload"] == {
            "workspace_id": WORKSPACE_ID,
            "session_id": SENDER_SESSION,
            "recipient_session_id": RECIPIENT_SESSION,
            "text": "hola",
            "correlation_id": None,
        }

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
    async def test_scoped_history_is_limited_to_the_owned_session(self):
        service = build_service()
        service.MessageRepository.list_messages = AsyncMock(
            return_value=[stored_message(500), stored_message(501)]
        )

        result, error = await service.list_messages(
            WORKSPACE_ID, SENDER_USER, session_id=SENDER_SESSION, limit=2,
            db=AsyncMock(),
        )

        assert error is None
        assert result.next_cursor is not None
        assert service.MessageRepository.list_messages.await_args is not None
        assert (
            service.MessageRepository.list_messages.await_args.kwargs[
                "participant_session_ids"
            ]
            == [SENDER_SESSION]
        )

    @pytest.mark.asyncio
    async def test_unscoped_history_uses_every_participating_session(self):
        service = build_service()
        service.SessionRepository.list_sessions = AsyncMock(
            return_value=[
                session(SENDER_SESSION),
                session(SECOND_SENDER_SESSION, actor_profile_id=11),
            ]
        )

        result, error = await service.list_messages(
            WORKSPACE_ID, SENDER_USER, db=AsyncMock()
        )

        assert error is None
        assert result.items == []
        assert service.SessionRepository.list_sessions.await_args is not None
        assert (
            service.SessionRepository.list_sessions.await_args.kwargs["user_id"]
            == SENDER_USER
        )
        assert (
            service.MessageRepository.list_messages.await_args.kwargs[
                "participant_session_ids"
            ]
            == [SENDER_SESSION, SECOND_SENDER_SESSION]
        )
        service.SessionService.require_participant_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_unscoped_history_is_empty_without_sessions(self):
        service = build_service()
        service.SessionRepository.list_sessions = AsyncMock(return_value=[])

        result, error = await service.list_messages(
            WORKSPACE_ID, SENDER_USER, db=AsyncMock()
        )

        assert error is None
        assert result.items == []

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


# ---------------------------------------------------------------------------
# Repositorio: el filtro de participación vive en la consulta, no en el
# cliente. Se prueba contra una base real para demostrar que un miembro del
# Workspace no recibe el cuerpo de conversaciones ajenas.
# ---------------------------------------------------------------------------


@pytest.fixture
async def message_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(cast(Table, Message.__table__).create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def add_message(
    db,
    *,
    session_id: int,
    recipient_session_id: int,
    body: str,
    created_at: datetime,
    workspace_id: int = WORKSPACE_ID,
    is_deleted: bool = False,
    correlation_id: str | None = None,
    kind: str = MESSAGE_REQUEST,
) -> Message:
    row = Message(
        workspace_id=workspace_id,
        session_id=session_id,
        sender_user_id=SENDER_USER,
        sender_actor_id=SENDER_ACTOR,
        recipient_session_id=recipient_session_id,
        recipient_actor_id=RECIPIENT_ACTOR,
        body=body,
        language="en",
        kind=kind,
        correlation_id=correlation_id,
        status="persisted",
        created_at=created_at,
        is_deleted=is_deleted,
    )
    await row.save(db)
    return row


class TestHistoryRepository:
    @pytest.mark.asyncio
    async def test_only_the_participating_sessions_are_returned(self, message_db):
        base = datetime(2026, 11, 3, 12, 0)
        sent = await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="enviado",
            created_at=base,
        )
        received = await add_message(
            message_db,
            session_id=RECIPIENT_SESSION,
            recipient_session_id=SECOND_SENDER_SESSION,
            body="recibido",
            created_at=base + timedelta(seconds=1),
        )
        await add_message(
            message_db,
            session_id=RECIPIENT_SESSION,
            recipient_session_id=UNRELATED_SESSION,
            body="ajeno",
            created_at=base + timedelta(seconds=2),
        )

        rows = await MessageRepository().list_messages(
            WORKSPACE_ID,
            participant_session_ids=[SENDER_SESSION, SECOND_SENDER_SESSION],
            db=message_db,
        )

        assert [row.id for row in rows] == [sent.id, received.id]
        assert [row.body for row in rows] == ["enviado", "recibido"]

    @pytest.mark.asyncio
    async def test_messages_from_another_workspace_are_excluded(self, message_db):
        base = datetime(2026, 11, 3, 12, 0)
        await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="otro workspace",
            created_at=base,
            workspace_id=OTHER_WORKSPACE_ID,
        )

        rows = await MessageRepository().list_messages(
            WORKSPACE_ID,
            participant_session_ids=[SENDER_SESSION],
            db=message_db,
        )

        assert rows == []

    @pytest.mark.asyncio
    async def test_deleted_messages_are_excluded(self, message_db):
        base = datetime(2026, 11, 3, 12, 0)
        await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="borrado",
            created_at=base,
            is_deleted=True,
        )

        rows = await MessageRepository().list_messages(
            WORKSPACE_ID,
            participant_session_ids=[SENDER_SESSION],
            db=message_db,
        )

        assert rows == []

    @pytest.mark.asyncio
    async def test_no_participating_sessions_returns_nothing(self, message_db):
        base = datetime(2026, 11, 3, 12, 0)
        await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="no visible",
            created_at=base,
        )

        rows = await MessageRepository().list_messages(
            WORKSPACE_ID, participant_session_ids=[], db=message_db
        )

        assert rows == []

    @pytest.mark.asyncio
    async def test_the_cursor_keeps_the_stable_order(self, message_db):
        base = datetime(2026, 11, 3, 12, 0)
        first = await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="primero",
            created_at=base,
        )
        second = await add_message(
            message_db,
            session_id=RECIPIENT_SESSION,
            recipient_session_id=SENDER_SESSION,
            body="segundo",
            created_at=base + timedelta(seconds=1),
        )
        third = await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="tercero",
            created_at=base + timedelta(seconds=2),
        )

        rows = await MessageRepository().list_messages(
            WORKSPACE_ID,
            participant_session_ids=[SENDER_SESSION, RECIPIENT_SESSION],
            after=(first.created_at, first.id),
            limit=2,
            db=message_db,
        )

        assert [row.id for row in rows] == [second.id, third.id]


class TestCorrelationRepository:
    @pytest.mark.asyncio
    async def test_a_request_is_found_by_its_correlation(self, message_db):
        base = datetime(2026, 11, 3, 12, 0)
        request = await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="pregunta",
            created_at=base,
            correlation_id="corr-1",
        )

        found = await MessageRepository().get_request_by_correlation(
            WORKSPACE_ID, "corr-1", db=message_db
        )

        assert found is not None
        assert found.id == request.id
        assert found.correlation_id == "corr-1"
        assert found.kind == MESSAGE_REQUEST

    @pytest.mark.asyncio
    async def test_a_correlation_from_another_workspace_is_not_returned(
        self, message_db
    ):
        base = datetime(2026, 11, 3, 12, 0)
        await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="otro workspace",
            created_at=base,
            workspace_id=OTHER_WORKSPACE_ID,
            correlation_id="corr-1",
        )

        found = await MessageRepository().get_request_by_correlation(
            WORKSPACE_ID, "corr-1", db=message_db
        )

        assert found is None

    @pytest.mark.asyncio
    async def test_a_response_does_not_satisfy_the_correlation_lookup(
        self, message_db
    ):
        base = datetime(2026, 11, 3, 12, 0)
        await add_message(
            message_db,
            session_id=RECIPIENT_SESSION,
            recipient_session_id=SENDER_SESSION,
            body="respuesta",
            created_at=base,
            correlation_id="corr-1",
            kind=MESSAGE_RESPONSE,
        )

        found = await MessageRepository().get_request_by_correlation(
            WORKSPACE_ID, "corr-1", db=message_db
        )

        assert found is None

    @pytest.mark.asyncio
    async def test_a_deleted_request_is_not_returned(self, message_db):
        base = datetime(2026, 11, 3, 12, 0)
        await add_message(
            message_db,
            session_id=SENDER_SESSION,
            recipient_session_id=RECIPIENT_SESSION,
            body="borrado",
            created_at=base,
            correlation_id="corr-1",
            is_deleted=True,
        )

        found = await MessageRepository().get_request_by_correlation(
            WORKSPACE_ID, "corr-1", db=message_db
        )

        assert found is None
