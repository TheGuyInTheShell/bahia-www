"""Provisión del corpus al crear un Workspace.

La carpeta debe existir antes de anunciar el workspace. Si la provisión
falla, no se crea la fila del workspace.
"""

from typing import cast
from unittest.mock import AsyncMock

import pytest

from core.lib.decorators.exceptions import BaseError
from src.modules.workspaces.membership.repository import MembershipRepository
from src.modules.workspaces.workspace.repository import WorkspaceRepository
from src.modules.workspaces.workspace.schemas import WorkspaceRead
from src.modules.workspaces.workspace.services import WorkspaceService


class FakeWorkspaceRepository:
    def __init__(self):
        self.created = None

    async def get_workspace_by_slug(self, slug, db=None):
        return None

    async def create_workspace(
        self,
        slug,
        title,
        description,
        goals,
        visibility,
        access_mode,
        owner_user_id,
        repo_ref,
        db=None,
    ):
        self.created = {
            "slug": slug,
            "title": title,
            "repo_ref": repo_ref,
            "owner_user_id": owner_user_id,
        }
        return WorkspaceRead(
            id=1,
            uid="ws-1",
            slug=slug,
            title=title,
            description=description,
            goals=goals,
            visibility=visibility,
            access_mode=access_mode,
            owner_user_id=owner_user_id,
            status="active",
            repo_ref=repo_ref,
        )


class FakeMembershipRepository:
    async def create_membership(self, **kwargs):
        return None


class FakeProvisioner:
    def __init__(self, error=None):
        self.error = error
        self.calls = []

    async def provision(self, repo_ref, title, user_id=0, db=None):
        self.calls.append((repo_ref, title, user_id))
        return [], self.error


class FakeError(BaseError):
    code = "PROVISION_FAILED"
    message = "Provisioning failed."


def build_service(provisioner):
    service = WorkspaceService()
    service.WorkspaceRepository = cast(WorkspaceRepository, FakeWorkspaceRepository())
    service.MembershipRepository = cast(
        MembershipRepository, FakeMembershipRepository()
    )
    service.WorkspaceCorpusProvisioner = provisioner
    service.AuthorizationService = AsyncMock()
    return service


class TestCreateWorkspaceProvisioning:
    @pytest.mark.asyncio
    async def test_the_corpus_is_provisioned_before_the_row(self):
        provisioner = FakeProvisioner()
        service = build_service(provisioner)

        workspace, error = await service.create_workspace(
            owner_user_id=7,
            title="Equipo",
            db=AsyncMock(),
        )

        assert error is None
        assert provisioner.calls == [("workspace/equipo", "Equipo", 7)]
        assert service.WorkspaceRepository.created["repo_ref"] == "workspace/equipo"
        assert workspace.slug == "equipo"

    @pytest.mark.asyncio
    async def test_a_provisioning_failure_does_not_create_the_workspace(self):
        provisioner = FakeProvisioner(error=FakeError())
        service = build_service(provisioner)

        _workspace, error = await service.create_workspace(
            owner_user_id=7,
            title="Equipo",
            db=AsyncMock(),
        )

        assert error is not None
        assert error.code == "PROVISION_FAILED"
        assert service.WorkspaceRepository.created is None
