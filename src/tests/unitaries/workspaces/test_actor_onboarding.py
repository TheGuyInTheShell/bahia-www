"""Onboarding del Actor.

La primera vez que un User entra a un Workspace define su Actor: título,
descripción de conocimiento y requisitos de entrada. Los ingresos siguientes
reutilizan esa definición y permiten editarla.
"""

from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from src.modules.workspaces.actor.schemas import (
    ActorProfileRead,
    ActorProfileUpdate,
    ActorProfileWrite,
)
from src.modules.workspaces.actor.services import ActorService
from src.modules.workspaces.authorization.exceptions import ActorImpersonationError
from src.modules.workspaces.exceptions import CapabilityDeniedError

WORKSPACE_ID = 7
USER_ID = 1


def build_service() -> ActorService:
    service = ActorService()
    service.ActorRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.AuthorizationService.resolve_capabilities = AsyncMock(
        return_value=(["read"], None)
    )
    return service


def valid_profile() -> ActorProfileWrite:
    return ActorProfileWrite(
        title="Analista de operaciones",
        knowledge_description="Trabaja con el pipeline de datos y sus incidencias.",
    )


def actor_read(actor_id: int = 10, user_id: int = USER_ID) -> ActorProfileRead:
    return ActorProfileRead(
        id=actor_id,
        workspace_id=WORKSPACE_ID,
        user_id=user_id,
        title="Analista de operaciones",
        knowledge_description="Trabaja con el pipeline de datos y sus incidencias.",
        entry_requirements="",
    )


class TestProfileDefinition:
    def test_title_is_required(self):
        with pytest.raises(ValidationError):
            ActorProfileWrite.model_validate(
                {
                    "title": "",
                    "knowledge_description": "Contexto",
                }
            )

    def test_knowledge_description_is_required(self):
        with pytest.raises(ValidationError):
            ActorProfileWrite.model_validate(
                {
                    "title": "Analista",
                    "knowledge_description": "",
                }
            )

    def test_entry_requirements_are_not_part_of_the_write_contract(self):
        profile = valid_profile()
        assert profile.model_dump() == {
            "title": "Analista de operaciones",
            "knowledge_description": "Trabaja con el pipeline de datos y sus incidencias.",
        }

    def test_legacy_entry_requirements_are_rejected_on_new_writes(self):
        with pytest.raises(ValidationError):
            ActorProfileWrite.model_validate(
                {
                    "title": "Analista",
                    "knowledge_description": "Contexto",
                    "entry_requirements": "No pertenece al Actor",
                }
            )


class TestUpsert:
    @pytest.mark.asyncio
    async def test_first_entry_creates_the_profile(self):
        service = build_service()
        service.ActorRepository.upsert_actor_profile = AsyncMock(
            return_value=actor_read(actor_id=10)
        )

        db = AsyncMock()
        result, error = await service.upsert_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=db
        )

        assert error is None
        assert result.id == 10
        service.ActorRepository.upsert_actor_profile.assert_awaited_once()
        assert service.AuthorizationService.resolve_capabilities.await_args is not None
        assert service.AuthorizationService.resolve_capabilities.await_args.kwargs[
            "require_actor"
        ] is False
        assert service.ActorRepository.upsert_actor_profile.await_args is not None
        assert service.ActorRepository.upsert_actor_profile.await_args.kwargs == {
            "workspace_id": WORKSPACE_ID,
            "user_id": USER_ID,
            "title": "Analista de operaciones",
            "knowledge_description": "Trabaja con el pipeline de datos y sus incidencias.",
            "db": db,
        }

    @pytest.mark.asyncio
    async def test_second_entry_reuses_the_stored_profile(self):
        """Entrar de nuevo no vuelve a exigir la definición."""
        service = build_service()
        service.ActorRepository.get_actor_profile = AsyncMock(
            return_value=AsyncMock(id=11, title="Analista")
        )
        service.ActorRepository.upsert_actor_profile = AsyncMock(
            return_value=actor_read(actor_id=11)
        )

        _, error = await service.upsert_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=AsyncMock()
        )

        assert error is None
        service.ActorRepository.upsert_actor_profile.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_upsert_reports_not_found_when_the_profile_vanishes(self):
        service = build_service()
        service.ActorRepository.upsert_actor_profile = AsyncMock(return_value=None)

        result, error = await service.upsert_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=AsyncMock()
        )

        assert result is None
        assert getattr(error, "code", None) == "ACTOR_PROFILE_NOT_FOUND"

    @pytest.mark.asyncio
    async def test_non_member_cannot_define_a_profile(self):
        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.upsert_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.ActorRepository.upsert_actor_profile.assert_not_called()

    @pytest.mark.asyncio
    async def test_listing_actors_requires_membership(self):
        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )
        service.ActorRepository.list_actors = AsyncMock(return_value=[])

        result, error = await service.list_actors(
            WORKSPACE_ID, USER_ID, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.ActorRepository.list_actors.assert_not_called()


class TestCreateActor:
    @pytest.mark.asyncio
    async def test_create_actor_creates_a_new_actor_for_the_user(self):
        """Un User con dos Actors en un Workspace puede crear el segundo."""
        service = build_service()
        service.ActorRepository.create_actor_profile = AsyncMock(
            return_value=actor_read(actor_id=11)
        )

        result, error = await service.create_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=AsyncMock()
        )

        assert error is None
        assert result.id == 11
        service.ActorRepository.create_actor_profile.assert_awaited_once()
        assert service.AuthorizationService.resolve_capabilities.await_args is not None
        assert service.AuthorizationService.resolve_capabilities.await_args.kwargs[
            "require_actor"
        ] is False
        assert service.ActorRepository.create_actor_profile.await_args is not None
        assert service.ActorRepository.create_actor_profile.await_args.kwargs == {
            "workspace_id": WORKSPACE_ID,
            "user_id": USER_ID,
            "title": "Analista de operaciones",
            "knowledge_description": "Trabaja con el pipeline de datos y sus incidencias.",
            "db": service.ActorRepository.create_actor_profile.await_args.kwargs["db"],
        }

    @pytest.mark.asyncio
    async def test_create_actor_requires_membership(self):
        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.create_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.ActorRepository.create_actor_profile.assert_not_called()


class TestListOwnActors:
    @pytest.mark.asyncio
    async def test_list_own_actors_returns_the_users_complete_profiles(self):
        """``/actors/mine`` lista todos los perfiles completos del User."""
        service = build_service()
        profiles = [actor_read(actor_id=10), actor_read(actor_id=11)]

        service.ActorRepository.list_actor_profiles_by_user = AsyncMock(
            return_value=profiles
        )

        result, error = await service.list_own_actors(
            WORKSPACE_ID, USER_ID, db=AsyncMock()
        )

        assert error is None
        assert result == profiles
        service.ActorRepository.list_actor_profiles_by_user.assert_awaited_once()


class TestUpdateActor:
    @pytest.mark.asyncio
    async def test_update_actor_requires_current_membership(self):
        """Perder la membresía retira el acceso aunque el Actor siga existiendo."""
        service = build_service()
        service.AuthorizationService.resolve_capabilities = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.update_actor_profile(
            10, USER_ID, WORKSPACE_ID, valid_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.AuthorizationService.require_actor_ownership.assert_not_called()
        service.ActorRepository.update_actor_profile.assert_not_called()

    @pytest.mark.asyncio
    async def test_update_actor_requires_owner(self):
        """Solo el User dueño del Actor en el Workspace puede actualizarlo."""
        service = build_service()
        service.AuthorizationService.require_actor_ownership = AsyncMock(
            return_value=(None, ActorImpersonationError())
        )

        result, error = await service.update_actor_profile(
            10, USER_ID, WORKSPACE_ID, valid_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, ActorImpersonationError)
        service.ActorRepository.update_actor_profile.assert_not_called()

    @pytest.mark.asyncio
    async def test_update_actor_updates_the_owned_actor(self):
        service = build_service()
        service.AuthorizationService.require_actor_ownership = AsyncMock(
            return_value=(actor_read(actor_id=11), None)
        )
        service.ActorRepository.update_actor_profile = AsyncMock(
            return_value=actor_read(actor_id=11)
        )

        result, error = await service.update_actor_profile(
            11, USER_ID, WORKSPACE_ID, valid_profile(), db=AsyncMock()
        )

        assert error is None
        assert result.id == 11
        assert service.AuthorizationService.resolve_capabilities.await_args is not None
        assert service.AuthorizationService.resolve_capabilities.await_args.kwargs[
            "require_actor"
        ] is False
        service.ActorRepository.update_actor_profile.assert_awaited_once()
        assert service.ActorRepository.update_actor_profile.await_args is not None
        assert service.ActorRepository.update_actor_profile.await_args.kwargs == {
            "actor_profile_id": 11,
            "title": "Analista de operaciones",
            "knowledge_description": "Trabaja con el pipeline de datos y sus incidencias.",
            "db": service.ActorRepository.update_actor_profile.await_args.kwargs["db"],
        }

    @pytest.mark.asyncio
    async def test_partial_update_sends_only_the_provided_field(self):
        service = build_service()
        service.AuthorizationService.require_actor_ownership = AsyncMock(
            return_value=(actor_read(actor_id=11), None)
        )
        service.ActorRepository.update_actor_profile = AsyncMock(
            return_value=actor_read(actor_id=11)
        )

        await service.update_actor_profile(
            11,
            USER_ID,
            WORKSPACE_ID,
            ActorProfileUpdate(title="Revisor"),
            db=AsyncMock(),
        )

        assert service.ActorRepository.update_actor_profile.await_args is not None
        assert service.ActorRepository.update_actor_profile.await_args.kwargs[
            "title"
        ] == "Revisor"
        assert (
            service.ActorRepository.update_actor_profile.await_args.kwargs[
                "knowledge_description"
            ]
            is None
        )

    @pytest.mark.asyncio
    async def test_update_reports_not_found_when_the_actor_vanishes(self):
        """El Actor puede desaparecer entre la comprobación y la escritura."""
        service = build_service()
        service.AuthorizationService.require_actor_ownership = AsyncMock(
            return_value=(actor_read(actor_id=11), None)
        )
        service.ActorRepository.update_actor_profile = AsyncMock(return_value=None)

        result, error = await service.update_actor_profile(
            11, USER_ID, WORKSPACE_ID, valid_profile(), db=AsyncMock()
        )

        assert result is None
        assert getattr(error, "code", None) == "ACTOR_PROFILE_NOT_FOUND"

