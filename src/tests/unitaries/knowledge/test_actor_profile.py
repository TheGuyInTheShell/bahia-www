from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from src.modules.knowledge.actor.schemas import KnowledgeActorWrite
from src.modules.knowledge.actor.services import KnowledgeActorService
from src.modules.knowledge.actor.exceptions import KnowledgeActorNotFoundError


USER_ID = 17


def valid_profile() -> KnowledgeActorWrite:
    return KnowledgeActorWrite(
        title="Investigadora",
        knowledge_description="Investiga referencias y procedencia del corpus.",
    )


def build_service() -> KnowledgeActorService:
    service = KnowledgeActorService()
    service.KnowledgeActorRepository = AsyncMock()
    return service


class TestKnowledgeActorWrite:
    def test_write_contains_only_actor_context(self):
        assert valid_profile().model_dump() == {
            "title": "Investigadora",
            "knowledge_description": "Investiga referencias y procedencia del corpus.",
        }

    def test_user_id_is_not_client_controlled(self):
        with pytest.raises(ValidationError):
            KnowledgeActorWrite.model_validate(
                {
                    "title": "Investigadora",
                    "knowledge_description": "Descripción",
                    "user_id": 999,
                }
            )


class TestKnowledgeActorService:
    @pytest.mark.asyncio
    async def test_missing_profile_is_a_distinct_onboarding_state(self):
        service = build_service()
        service.KnowledgeActorRepository.get_by_user_id.return_value = None

        result, error = await service.get_actor_profile(USER_ID, db=AsyncMock())

        assert result is None
        assert isinstance(error, KnowledgeActorNotFoundError)

    @pytest.mark.asyncio
    async def test_upsert_uses_authenticated_user_and_only_actor_fields(self):
        service = build_service()
        expected = object()
        service.KnowledgeActorRepository.upsert_actor_profile.return_value = expected
        db = AsyncMock()

        result, error = await service.upsert_actor_profile(
            USER_ID, valid_profile(), db=db
        )

        assert error is None
        assert result is expected
        service.KnowledgeActorRepository.upsert_actor_profile.assert_awaited_once_with(
            user_id=USER_ID,
            title="Investigadora",
            knowledge_description="Investiga referencias y procedencia del corpus.",
            db=db,
        )
