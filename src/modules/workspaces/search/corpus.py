"""Buscador léxico sobre el corpus Git de un Workspace.

Se construye por búsqueda a partir de la referencia autorizada: nunca
conserva un repositorio de otro Workspace.
"""

from pathlib import Path
from typing import Sequence

from ...documents.git.locator import RepositoryLocator
from ...documents.git.services import GitService
from ...documents.search.schemas import SearchHit
from ...documents.search.services import DocumentService


class WorkspaceCorpusSearcher:
    """Recupera fragmentos del repositorio autorizado de un Workspace."""

    def __init__(self, locator: RepositoryLocator | None = None) -> None:
        self._locator = locator or RepositoryLocator()

    def search(
        self,
        repo_ref: str,
        query: str,
        prefixes: Sequence[str] | None = None,
        limit: int = 10,
    ) -> list[SearchHit]:
        root = Path(self._locator.resolve(repo_ref))
        git = GitService(root, repo_id=repo_ref)
        if not git.is_repository():
            return []
        return DocumentService(git).search_lexical(
            query, prefixes=prefixes, limit=limit
        )
