"""Carpetas de áreas de Knowledge.

Crear un área no es solo una fila: la carpeta y su ``index.md`` son el
contrato que el backend usa para validar el destino de un documento.
"""

from pathlib import Path

import pytest

from src.modules.documents.git.services import GitService
from src.modules.documents.search.services import read_frontmatter
from src.modules.knowledge.area.folders import KnowledgeAreaFolderService


@pytest.fixture
def git(tmp_path: Path) -> GitService:
    service = GitService(tmp_path / "knowledge", repo_id="knowledge")
    service.ensure_repository()
    return service


class TestAreaFolderCreation:
    @pytest.mark.asyncio
    async def test_creating_an_area_writes_the_folder_index_and_commit(self, git):
        service = KnowledgeAreaFolderService(git=git)

        path, error = await service.create_area_folder(
            category="definitions",
            slug="sistemas",
            title="Sistemas",
            description="Conceptos y manuales de sistemas.",
            user_id=1,
        )

        assert error is None
        assert path == "definitions/sistemas/index.md"
        content = git.read(path)
        assert read_frontmatter(content)["type"] == "definition"
        assert git.head_commit_for(path)

    @pytest.mark.asyncio
    async def test_an_unknown_category_is_rejected(self, git):
        service = KnowledgeAreaFolderService(git=git)

        _path, error = await service.create_area_folder(
            category="invented",
            slug="sistemas",
            title="Sistemas",
            description="",
            user_id=1,
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"

    @pytest.mark.asyncio
    async def test_shared_is_reserved_for_provisioning(self, git):
        service = KnowledgeAreaFolderService(git=git)

        _path, error = await service.create_area_folder(
            category="definitions",
            slug="shared",
            title="Compartido",
            description="",
            user_id=1,
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"

    @pytest.mark.asyncio
    async def test_an_area_cannot_be_created_twice(self, git):
        service = KnowledgeAreaFolderService(git=git)
        await service.create_area_folder(
            category="definitions",
            slug="sistemas",
            title="Sistemas",
            description="",
            user_id=1,
        )

        _path, error = await service.create_area_folder(
            category="definitions",
            slug="sistemas",
            title="Sistemas",
            description="",
            user_id=1,
        )

        assert error is not None
        assert error.code == "KNOWLEDGE_AREA_ALREADY_EXISTS"
