"""Provisión inicial del corpus de un Workspace.

Cada workspace nace con las seis categorías y su área transversal
``shared``. La operación es idempotente y no duplica commits.
"""

from pathlib import Path

import pytest

from src.modules.documents.constants import CATEGORY_TYPES, WORKSPACE_CATEGORIES
from src.modules.documents.git.locator import RepositoryLocator
from src.modules.documents.git.services import GitService
from src.modules.documents.search.services import read_frontmatter
from src.modules.workspaces.workspace.corpus import WorkspaceCorpusProvisioner


@pytest.fixture
def locator(tmp_path: Path) -> RepositoryLocator:
    return RepositoryLocator(root=tmp_path / "repos")


class TestWorkspaceProvisioning:
    @pytest.mark.asyncio
    async def test_provisions_six_categories_with_shared_indexes(self, locator, tmp_path):
        service = WorkspaceCorpusProvisioner(locator=locator)

        paths, error = await service.provision(
            repo_ref="workspace/equipo",
            title="Equipo",
            user_id=1,
        )

        assert error is None
        assert paths is not None
        assert len(paths) == len(WORKSPACE_CATEGORIES)
        git = GitService(tmp_path / "repos" / "equipo", repo_id="workspace/equipo")
        assert git.head_commit()
        for category in WORKSPACE_CATEGORIES:
            index_path = f"{category}/shared/index.md"
            assert git.exists(index_path)
            assert read_frontmatter(git.read(index_path))["type"] == CATEGORY_TYPES[category]

    @pytest.mark.asyncio
    async def test_provisioning_twice_is_idempotent(self, locator, tmp_path):
        service = WorkspaceCorpusProvisioner(locator=locator)
        await service.provision("workspace/equipo", "Equipo", user_id=1)
        git = GitService(tmp_path / "repos" / "equipo", repo_id="workspace/equipo")
        head = git.head_commit()

        paths, error = await service.provision("workspace/equipo", "Equipo", user_id=1)

        assert error is None
        assert paths == []
        assert git.head_commit() == head
