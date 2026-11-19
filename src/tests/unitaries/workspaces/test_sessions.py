"""Sesiones seleccionadas por Actor y catálogo de destinatarios.

Cada ChatSession selecciona un Actor propio del User autenticado: la creación
exige el Actor de forma explícita y nunca cae en un Actor implícito. El
catálogo de destinatarios expone solo la identidad mínima de las sesiones
alcanzables y se autoriza contra la membresía actual del User.
"""

from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from src.modules.workspaces.authorization.exceptions import ActorImpersonationError
from src.modules.workspaces.exceptions import CapabilityDeniedError
from src.modules.workspaces.session.schemas import (
    ChatSessionCreate,
    ChatSessionRead,
    RecipientSessionRead,
)
from src.modules.workspaces.session.services import SessionService

WORKSPACE_ID = 7
USER_ID = 1


def build_service() -> SessionService:
    service = SessionService()
    service.SessionRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.AuthorizationService.resolve_capabilities = AsyncMock(
        return_value=(["read"], None)
    )
    service.AuthorizationService.require_actor_ownership = AsyncMock(
        return_value=(None, None)
    )
    service.SessionRepository.get_active_session_for_actor = AsyncMock(
        return_value=None
    )
    return service


def session_read(
    session_id: int = 100,
    actor_profile_id: int | None = 11,
    owner_user_id: int = USER_ID,
) -> ChatSessionRead:
    return ChatSessionRead(
        id=session_id,
        workspace_id=WORKSPACE_ID,
        owner_user_id=owner_user_id,
        actor_profile_id=actor_profile_id,
        kind="user",
        status="active",
    )


class TestSessionCreationContract:
    def test_actor_profile_id_is_required_by_the_create_contract(self):
        with pytest.raises(ValidationError):
            ChatSessionCreate.model_validate({})

    def test_kind_alone_does_not_satisfy_the_actor_requirement(self):
        with pytest.raises(ValidationError):
            ChatSessionCreate.model_validate({"kind": "user"})

    def test_the_create_contract_keeps_the_selected_actor(self):
        payload = ChatSessionCreate(actor_profile_id=11, kind="user")

        assert payload.actor_profile_id == 11
        assert payload.kind == "user"


class TestCreateSession:
    @pytest.mark.asyncio
    async def test_creation_binds_the_explicit_owned_actor(self):
        service = build_service()
        service.SessionRepository.create_session = AsyncMock(
            return_value=session_read(session_id=100, actor_profile_id=11)
        )

        result, error = await service.create_session(
            WORKSPACE_ID,
            USER_ID,
            ChatSessionCreate(actor_profile_id=11),
            db=AsyncMock(),
        )

        assert error is None
        assert result.actor_profile_id == 11
        service.AuthorizationService.resolve_capabilities.assert_awaited_once()
        service.AuthorizationService.require_actor_ownership.assert_awaited_once()
        assert service.AuthorizationService.require_actor_ownership.await_args is not None
        ownership_args = (
            service.AuthorizationService.require_actor_ownership.await_args.args
        )
        assert ownership_args[0:3] == (11, USER_ID, WORKSPACE_ID)
        assert service.SessionRepository.create_session.await_args is not None
        assert (
            service.SessionRepository.create_session.await_args.kwargs[
                "actor_profile_id"
            ]
            == 11
        )

    @pytest.mark.asyncio
    async def test_creation_without_an_actor_is_rejected(self):
        """El service no cae en el primer Actor del User."""
        service = build_service()
        payload = ChatSessionCreate.model_construct(
            actor_profile_id=None, kind="user"
        )

        result, error = await service.create_session(
            WORKSPACE_ID, USER_ID, payload, db=AsyncMock()
        )

        assert result is None
        assert getattr(error, "code", None) == "ACTOR_PROFILE_REQUIRED"
        service.AuthorizationService.require_actor_ownership.assert_not_called()
        service.SessionRepository.create_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_foreign_or_unowned_actor_is_rejected(self):
        service = build_service()
        service.AuthorizationService.require_actor_ownership = AsyncMock(
            return_value=(None, ActorImpersonationError())
        )

        result, error = await service.create_session(
            WORKSPACE_ID,
            USER_ID,
            ChatSessionCreate(actor_profile_id=99),
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, ActorImpersonationError)
        service.SessionRepository.create_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_creation_requires_current_membership(self):
        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.create_session(
            WORKSPACE_ID,
            USER_ID,
            ChatSessionCreate(actor_profile_id=11),
            db=AsyncMock(),
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.AuthorizationService.require_actor_ownership.assert_not_called()
        service.SessionRepository.create_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_an_existing_active_session_is_reused_for_the_same_actor(self):
        service = build_service()
        existing = session_read(session_id=100, actor_profile_id=11)
        service.SessionRepository.get_active_session_for_actor = AsyncMock(
            return_value=existing
        )

        result, error = await service.create_session(
            WORKSPACE_ID,
            USER_ID,
            ChatSessionCreate(actor_profile_id=11),
            db=AsyncMock(),
        )

        assert error is None
        assert result.id == 100
        service.SessionRepository.create_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_two_sessions_can_select_different_actors(self):
        service = build_service()
        service.SessionRepository.create_session = AsyncMock(
            side_effect=[
                session_read(session_id=100, actor_profile_id=11),
                session_read(session_id=101, actor_profile_id=12),
            ]
        )

        first, first_error = await service.create_session(
            WORKSPACE_ID,
            USER_ID,
            ChatSessionCreate(actor_profile_id=11),
            db=AsyncMock(),
        )
        second, second_error = await service.create_session(
            WORKSPACE_ID,
            USER_ID,
            ChatSessionCreate(actor_profile_id=12),
            db=AsyncMock(),
        )

        assert first_error is None
        assert second_error is None
        assert (first.id, second.id) == (100, 101)
        assert (first.actor_profile_id, second.actor_profile_id) == (11, 12)
        selected = [
            call.kwargs["actor_profile_id"]
            for call in service.SessionRepository.create_session.await_args_list
        ]
        assert selected == [11, 12]


class TestOwnSessions:
    @pytest.mark.asyncio
    async def test_listing_sessions_stays_restricted_to_the_authenticated_user(self):
        service = build_service()
        service.SessionRepository.list_sessions = AsyncMock(return_value=[])

        result, error = await service.list_sessions(
            WORKSPACE_ID, USER_ID, db=AsyncMock()
        )

        assert error is None
        assert result == []
        assert service.SessionRepository.list_sessions.await_args is not None
        assert (
            service.SessionRepository.list_sessions.await_args.kwargs["user_id"]
            == USER_ID
        )


class TestRecipientCatalogContract:
    def test_the_catalog_exposes_only_the_allowed_fields(self):
        assert set(RecipientSessionRead.model_fields) == {
            "session_id",
            "actor_id",
            "actor_title",
            "knowledge_description",
            "user_id",
            "created_at",
        }


class TestRecipientCatalogService:
    @pytest.mark.asyncio
    async def test_catalog_requires_current_membership(self):
        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.list_recipient_sessions(
            WORKSPACE_ID, USER_ID, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.SessionRepository.list_recipient_sessions.assert_not_called()

    @pytest.mark.asyncio
    async def test_catalog_returns_the_authorized_session_entries(self):
        service = build_service()
        entries = [
            RecipientSessionRead(
                session_id=100,
                actor_id=10,
                actor_title="Analista de operaciones",
                knowledge_description="Analiza operaciones y sus incidencias.",
                user_id=2,
            ),
            RecipientSessionRead(
                session_id=101,
                actor_id=11,
                actor_title="Revisor de conocimiento",
                knowledge_description="Revisa el conocimiento compartido.",
                user_id=3,
            ),
        ]
        service.SessionRepository.list_recipient_sessions = AsyncMock(
            return_value=entries
        )

        result, error = await service.list_recipient_sessions(
            WORKSPACE_ID, USER_ID, db=AsyncMock()
        )

        assert error is None
        assert result == entries
        assert [entry.knowledge_description for entry in result] == [
            "Analiza operaciones y sus incidencias.",
            "Revisa el conocimiento compartido.",
        ]
        assert service.SessionRepository.list_recipient_sessions.await_args is not None
        assert (
            service.SessionRepository.list_recipient_sessions.await_args.args[0]
            == WORKSPACE_ID
        )
