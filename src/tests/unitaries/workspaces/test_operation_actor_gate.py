from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.operation.services import OperationService
from src.modules.workspaces.exceptions import ActorProfileRequiredError


def build_service() -> OperationService:
    service = OperationService()
    service.OperationRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.AuthorizationService.resolve_capabilities.return_value = (
        None,
        ActorProfileRequiredError(),
    )
    return service


class TestOperationActorGate:
    @pytest.mark.asyncio
    async def test_reading_workspace_operation_requires_actor(self):
        service = build_service()
        service.OperationRepository.get_operation.return_value = SimpleNamespace(
            id=3, workspace_id=7, actor_user_id=1
        )

        result, error = await service.get_operation(3, user_id=1)

        assert result is None
        assert getattr(error, "code", None) == "ACTOR_PROFILE_REQUIRED"

    @pytest.mark.asyncio
    async def test_rejecting_workspace_operation_requires_actor(self):
        service = build_service()
        service.OperationRepository.get_operation.return_value = SimpleNamespace(
            id=3, workspace_id=7, actor_user_id=1
        )

        result, error = await service.reject(3, user_id=1)

        assert result is None
        assert getattr(error, "code", None) == "ACTOR_PROFILE_REQUIRED"
        service.OperationRepository.update_operation.assert_not_awaited()
