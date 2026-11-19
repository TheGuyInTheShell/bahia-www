from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.actor.schemas import ActorProfileWrite
from src.modules.workspaces.membership.services import MembershipService
from src.modules.workspaces.membership.schemas import MembershipRead
from src.modules.workspaces.workspace.schemas import WorkspaceRead


WORKSPACE_ID = 7
USER_ID = 2


def profile() -> ActorProfileWrite:
    return ActorProfileWrite(
        title="Analista",
        knowledge_description="Conoce el dominio de operaciones.",
    )


def workspace() -> WorkspaceRead:
    return WorkspaceRead(
        id=WORKSPACE_ID,
        uid="workspace-uid",
        slug="publico",
        title="Público",
        description="",
        goals="",
        visibility="public",
        access_mode="read",
        owner_user_id=1,
        status="active",
        repo_ref="workspace/publico",
    )


def membership() -> MembershipRead:
    return MembershipRead(
        id=9,
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        capabilities=["read"],
        status="active",
    )


def build_service() -> MembershipService:
    service = MembershipService()
    service.WorkspaceRepository = AsyncMock()
    service.MembershipRepository = AsyncMock()
    service.ActorRepository = AsyncMock()
    return service


class TestJoinWithActor:
    @pytest.mark.asyncio
    async def test_join_persists_membership_and_actor_in_one_commit(self):
        service = build_service()
        service.WorkspaceRepository.get_workspace.return_value = workspace()
        service.MembershipRepository.get_membership.return_value = None
        service.MembershipRepository.create_membership.return_value = membership()
        service.ActorRepository.upsert_actor_profile.return_value = object()
        db = AsyncMock()

        result, error = await service.join_workspace(
            WORKSPACE_ID, USER_ID, actor_profile=profile(), db=db
        )

        assert error is None
        assert result == membership()
        service.MembershipRepository.create_membership.assert_awaited_once()
        assert service.MembershipRepository.create_membership.await_args.kwargs[
            "auto_commit"
        ] is False
        service.ActorRepository.upsert_actor_profile.assert_awaited_once()
        assert service.ActorRepository.upsert_actor_profile.await_args is not None
        assert "entry_requirements" not in service.ActorRepository.upsert_actor_profile.await_args.kwargs
        assert service.ActorRepository.upsert_actor_profile.await_args.kwargs[
            "auto_commit"
        ] is False
        cast(Any, service.MembershipRepository).commit.assert_awaited_once_with(db)

    @pytest.mark.asyncio
    async def test_actor_failure_rolls_back_new_membership(self):
        service = build_service()
        service.WorkspaceRepository.get_workspace.return_value = workspace()
        service.MembershipRepository.get_membership.return_value = None
        service.MembershipRepository.create_membership.return_value = membership()
        service.ActorRepository.upsert_actor_profile.side_effect = RuntimeError("db failure")
        db = AsyncMock()

        result, error = await service.join_workspace(
            WORKSPACE_ID, USER_ID, actor_profile=profile(), db=db
        )

        assert result is None
        assert error is not None
        membership_repository = cast(Any, service.MembershipRepository)
        membership_repository.rollback.assert_awaited_once_with(db)
        membership_repository.commit.assert_not_awaited()
