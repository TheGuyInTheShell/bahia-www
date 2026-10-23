"""Onboarding del Actor.

La primera vez que un User entra a un Workspace define su Actor: título,
descripción de conocimiento y requisitos de entrada. Los ingresos siguientes
reutilizan esa definición y permiten editarla.
"""

from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from src.modules.workspaces.actor.schemas import ActorProfileWrite
from src.modules.workspaces.actor.services import ActorService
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


class TestProfileDefinition:
    def test_title_is_required(self):
        with pytest.raises(ValidationError):
            ActorProfileWrite(
                title="",
                knowledge_description="Contexto",
                entry_requirements="Requisitos",
            )

    def test_knowledge_description_is_required(self):
        with pytest.raises(ValidationError):
            ActorProfileWrite(
                title="Analista",
                knowledge_description="",
                entry_requirements="Requisitos",
            )

    def test_entry_requirements_are_not_part_of_the_write_contract(self):
        profile = valid_profile()
        assert profile.model_dump() == {
            "title": "Analista de operaciones",
            "knowledge_description": "Trabaja con el pipeline de datos y sus incidencias.",
        }

    def test_legacy_entry_requirements_are_rejected_on_new_writes(self):
        with pytest.raises(ValidationError):
            ActorProfileWrite(
                title="Analista",
                knowledge_description="Contexto",
                entry_requirements="No pertenece al Actor",
            )


class TestUpsert:
    @pytest.mark.asyncio
    async def test_first_entry_creates_the_profile(self):
        service = build_service()
        service.ActorRepository.upsert_actor_profile = AsyncMock(
            return_value=None
        )

        db = AsyncMock()
        result, error = await service.upsert_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=db
        )

        assert error is None
        service.ActorRepository.upsert_actor_profile.assert_awaited_once()
        assert service.AuthorizationService.resolve_capabilities.await_args.kwargs[
            "require_actor"
        ] is False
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
        service.ActorRepository.upsert_actor_profile = AsyncMock(return_value=None)

        result, error = await service.upsert_actor_profile(
            WORKSPACE_ID, USER_ID, valid_profile(), db=AsyncMock()
        )

        assert error is None
        service.ActorRepository.upsert_actor_profile.assert_awaited_once()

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
