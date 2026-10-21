"""Aislamiento del corpus y localizador de repositorios.

La app bahía lee el corpus canónico. La frontera de seguridad
es el localizador: sólo las referencias declaradas resuelven, y siempre
dentro de la raíz del corpus.
"""

from pathlib import Path

import pytest

from src.modules.documents.errors import PathNotAllowedError
from src.modules.documents.git.locator import RepositoryLocator


@pytest.fixture
def locator(tmp_path: Path) -> RepositoryLocator:
    return RepositoryLocator(root=tmp_path / "repos", knowledge_ref="knowledge")


class TestLocator:
    def test_the_knowledge_repository_resolves(self, locator, tmp_path: Path):
        resolved = locator.resolve("knowledge")

        assert resolved == (tmp_path / "repos" / "knowledge").resolve()

    def test_a_workspace_repository_resolves(self, locator, tmp_path: Path):
        resolved = locator.resolve("workspace/equipo")

        assert resolved == (tmp_path / "repos" / "equipo").resolve()

    def test_an_undeclared_reference_is_rejected(self, locator):
        with pytest.raises(PathNotAllowedError):
            locator.resolve("otro/repositorio")

    def test_a_traversal_is_rejected(self, locator):
        with pytest.raises(PathNotAllowedError):
            locator.resolve("workspace/../../etc")

    def test_an_empty_reference_is_rejected(self, locator):
        with pytest.raises(PathNotAllowedError):
            locator.resolve("  ")

    def test_a_workspace_reference_without_a_slug_is_rejected(self, locator):
        with pytest.raises(PathNotAllowedError):
            locator.resolve("workspace/")

    def test_a_nested_slug_is_rejected(self, locator):
        with pytest.raises(PathNotAllowedError):
            locator.resolve("workspace/equipo/sub")

    def test_the_workspace_reference_is_built_from_the_slug(self, locator):
        assert locator.workspace_ref("equipo") == "workspace/equipo"

    def test_the_knowledge_reference_is_configurable(self, tmp_path: Path):
        locator = RepositoryLocator(root=tmp_path, knowledge_ref="global")

        assert locator.knowledge_ref() == "global"
        assert locator.resolve("global") == (tmp_path / "global").resolve()
