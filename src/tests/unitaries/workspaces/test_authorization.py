"""Autorización centrada en el User.

La identidad y las capacidades pertenecen al usuario autenticado. El Actor
solo aporta contexto: su descripción no concede permisos y un Actor ajeno es
suplantación.
"""

from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.actor.schemas import ActorProfileRead
from src.modules.workspaces.authorization.exceptions import ActorImpersonationError
from src.modules.workspaces.authorization.services import AuthorizationService
from src.modules.workspaces.capabilities import (
    CAPABILITY_EDIT,
    CAPABILITY_KNOWLEDGE_EDITOR,
    CAPABILITY_OWNER,
    CAPABILITY_PROMOTE,
    CAPABILITY_READ,
    capabilities_for_role,
    has_capability,
)
from src.modules.workspaces.exceptions import CapabilityDeniedError
from src.modules.workspaces.membership.schemas import MembershipRead
from src.modules.workspaces.workspace.exceptions import WorkspaceArchivedError
from src.modules.workspaces.workspace.schemas import WorkspaceRead

OWNER_USER = 1
OTHER_USER = 2
WORKSPACE_ID = 7


def membership(capabilities: list[str], user_id: int = OWNER_USER) -> MembershipRead:
    return MembershipRead(
        id=1,
        workspace_id=WORKSPACE_ID,
        user_id=user_id,
        capabilities=capabilities,
        status="active",
    )


def actor(user_id: int = OWNER_USER, workspace_id: int = WORKSPACE_ID) -> ActorProfileRead:
    return ActorProfileRead(
        id=10,
        workspace_id=workspace_id,
        user_id=user_id,
        title="Analista",
        knowledge_description="Contexto de conocimiento",
        entry_requirements="Requisitos de entrada",
    )


def workspace(status: str = "active", access_mode: str = "read") -> WorkspaceRead:
    return WorkspaceRead(
        id=WORKSPACE_ID,
        uid="ws-uid",
        slug="espacio",
        title="Espacio",
        description="",
        goals="",
        visibility="public",
        access_mode=access_mode,
        owner_user_id=OWNER_USER,
        status=status,
        repo_ref="workspace/espacio",
    )


def build_service() -> AuthorizationService:
    service = AuthorizationService()
    service.MembershipRepository = AsyncMock()
    service.ActorRepository = AsyncMock()
    service.WorkspaceRepository = AsyncMock()
    return service


class TestCapabilities:
    def test_roles_map_to_capabilities(self):
        assert capabilities_for_role("reader") == [CAPABILITY_READ]
        assert capabilities_for_role("editor") == [CAPABILITY_READ, CAPABILITY_EDIT]
        assert capabilities_for_role("owner") == [
            CAPABILITY_READ,
            CAPABILITY_EDIT,
            CAPABILITY_PROMOTE,
            CAPABILITY_OWNER,
        ]

    def test_readers_cannot_edit_or_promote(self):
        reader = capabilities_for_role("reader")
        assert has_capability(reader, CAPABILITY_READ)
        assert not has_capability(reader, CAPABILITY_EDIT)
        assert not has_capability(reader, CAPABILITY_PROMOTE)
        assert not has_capability(reader, CAPABILITY_OWNER)

    def test_knowledge_editor_is_never_inferred(self):
        for role in ("reader", "editor", "owner"):
            assert not has_capability(
                capabilities_for_role(role), CAPABILITY_KNOWLEDGE_EDITOR
            )

    def test_knowledge_editor_requires_explicit_grant(self):
        assert has_capability([CAPABILITY_KNOWLEDGE_EDITOR], CAPABILITY_KNOWLEDGE_EDITOR)


class TestRequireCapability:
    @pytest.mark.asyncio
    async def test_membership_grants_the_capability(self):
        service = build_service()
        service.MembershipRepository.get_membership = AsyncMock(
            return_value=membership([CAPABILITY_READ, CAPABILITY_EDIT])
        )

        result, error = await service.require_capability(
            WORKSPACE_ID, OWNER_USER, CAPABILITY_EDIT, db=AsyncMock()
        )

        assert error is None
        assert result.user_id == OWNER_USER

    @pytest.mark.asyncio
    async def test_missing_capability_is_denied(self):
        service = build_service()
        service.MembershipRepository.get_membership = AsyncMock(
            return_value=membership([CAPABILITY_READ])
        )

        result, error = await service.require_capability(
            WORKSPACE_ID, OWNER_USER, CAPABILITY_EDIT, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)

    @pytest.mark.asyncio
    async def test_non_member_is_denied(self):
        service = build_service()
        service.MembershipRepository.get_membership = AsyncMock(return_value=None)

        result, error = await service.require_capability(
            WORKSPACE_ID, OTHER_USER, CAPABILITY_READ, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)

    @pytest.mark.asyncio
    async def test_member_without_actor_cannot_use_workspace_capability(self):
        service = build_service()
        service.MembershipRepository.get_membership = AsyncMock(
            return_value=membership([CAPABILITY_READ])
        )
        service.ActorRepository.get_actor_profile = AsyncMock(return_value=None)

        result, error = await service.require_capability(
            WORKSPACE_ID, OWNER_USER, CAPABILITY_READ, db=AsyncMock()
        )

        assert result is None
        assert getattr(error, "code", None) == "ACTOR_PROFILE_REQUIRED"

    @pytest.mark.asyncio
    async def test_member_without_actor_can_resolve_membership_for_onboarding(self):
        service = build_service()
        service.MembershipRepository.get_membership = AsyncMock(
            return_value=membership([CAPABILITY_READ])
        )
        service.ActorRepository.get_actor_profile = AsyncMock(return_value=None)

        result, error = await service.resolve_capabilities(
            WORKSPACE_ID, OWNER_USER, require_actor=False, db=AsyncMock()
        )

        assert error is None
        assert result == [CAPABILITY_READ]

    @pytest.mark.asyncio
    async def test_resolve_capabilities_denies_non_member(self):
        service = build_service()
        service.MembershipRepository.get_membership = AsyncMock(return_value=None)

        result, error = await service.resolve_capabilities(
            WORKSPACE_ID, OTHER_USER, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)


class TestActorOwnership:
    @pytest.mark.asyncio
    async def test_own_actor_is_accepted(self):
        service = build_service()
        service.ActorRepository.get_actor_profile_by_id = AsyncMock(
            return_value=actor(user_id=OWNER_USER, workspace_id=WORKSPACE_ID)
        )

        result, error = await service.require_actor_ownership(
            10, OWNER_USER, WORKSPACE_ID, db=AsyncMock()
        )

        assert error is None
        assert result.id == 10

    @pytest.mark.asyncio
    async def test_actor_of_another_user_is_rejected(self):
        service = build_service()
        service.ActorRepository.get_actor_profile_by_id = AsyncMock(
            return_value=actor(user_id=OTHER_USER)
        )

        result, error = await service.require_actor_ownership(
            10, OWNER_USER, WORKSPACE_ID, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, ActorImpersonationError)

    @pytest.mark.asyncio
    async def test_actor_of_another_workspace_is_rejected(self):
        service = build_service()
        service.ActorRepository.get_actor_profile_by_id = AsyncMock(
            return_value=actor(user_id=OWNER_USER, workspace_id=99)
        )

        result, error = await service.require_actor_ownership(
            10, OWNER_USER, WORKSPACE_ID, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, ActorImpersonationError)

    @pytest.mark.asyncio
    async def test_unknown_actor_is_rejected(self):
        service = build_service()
        service.ActorRepository.get_actor_profile_by_id = AsyncMock(return_value=None)

        result, error = await service.require_actor_ownership(
            404, OWNER_USER, WORKSPACE_ID, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, ActorImpersonationError)


class TestWorkspaceAccess:
    @pytest.mark.asyncio
    async def test_archived_workspace_is_readable(self):
        service = build_service()
        service.WorkspaceRepository.get_workspace = AsyncMock(
            return_value=workspace(status="archived")
        )

        result, error = await service.get_workspace(WORKSPACE_ID, db=AsyncMock())

        assert error is None
        assert result.status == "archived"

    @pytest.mark.asyncio
    async def test_archived_workspace_rejects_writes(self):
        service = build_service()
        service.WorkspaceRepository.get_workspace = AsyncMock(
            return_value=workspace(status="archived")
        )

        result, error = await service.require_writable_workspace(
            WORKSPACE_ID, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, WorkspaceArchivedError)
