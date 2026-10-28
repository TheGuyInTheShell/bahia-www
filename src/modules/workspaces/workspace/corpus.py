"""Provisión del corpus inicial de un Workspace.

Cada Workspace nace con las seis categorías y el área transversal
``shared``. La operación es idempotente: repetirla no crea commits vacíos.
"""

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.register.service import Service

from ...documents.areas import area_index_content, area_index_path
from ...documents.commit_index.coordinator import CommitCoordinator, MarkdownChange
from ...documents.commit_index.pipeline import (
    NullCommitIndexer,
    NullMarkdownIndexer,
    WorkspaceMarkdownIndexer,
)
from ...documents.commit_index.services import CommitIndexService
from ...documents.constants import (
    KNOWLEDGE_SHARED_AREA,
    SCOPE_WORKSPACE,
    WORKSPACE_CATEGORIES,
)
from ...documents.git.locator import RepositoryLocator
from ...documents.git.schemas import CommitContext
from ...documents.git.services import GitService
from ...documents.index.services import IndexService


class WorkspaceCorpusProvisioner(Service):
    """Crea el repositorio y las carpetas base de un Workspace."""

    def __init__(self, locator: RepositoryLocator | None = None) -> None:
        super().__init__()
        self._locator = locator or RepositoryLocator()

    def _coordinator(self, git: GitService, db) -> CommitCoordinator:
        if db is None:
            return CommitCoordinator(
                git=git,
                markdown_indexer=NullMarkdownIndexer(),
                commit_indexer=NullCommitIndexer(),
            )
        from core.lib.register.container import resolve

        from ..document.services import DocumentRefService
        from ..embedding.services import EmbeddingService

        return CommitCoordinator(
            git=git,
            markdown_indexer=WorkspaceMarkdownIndexer(
                IndexService(git),
                resolve(DocumentRefService),
                resolve(EmbeddingService),
            ),
            commit_indexer=CommitIndexService(),
        )

    @handle_service_errors
    async def provision(
        self,
        repo_ref: str,
        title: str,
        user_id: int = 0,
        db=None,
    ) -> ServiceResult[list[str]]:
        """Crea las seis categorías con su índice ``shared`` si faltan."""
        root = self._locator.resolve(repo_ref)
        git = GitService(root, repo_id=repo_ref)
        git.ensure_repository()

        changes: list[MarkdownChange] = []
        for category in WORKSPACE_CATEGORIES:
            index_path = area_index_path(category, KNOWLEDGE_SHARED_AREA)
            if git.exists(index_path):
                continue
            changes.append(
                MarkdownChange(
                    index_path,
                    area_index_content(
                        category,
                        f"{title} · {category}",
                        f"Contenido transversal de {category} del workspace.",
                    ),
                )
            )

        if not changes:
            return [], None

        _, error = await self._coordinator(git, db).commit_content(
            scope=SCOPE_WORKSPACE,
            repo_ref=repo_ref,
            workspace_id=None,
            changes=changes,
            git_message="Provision workspace corpus",
            context=CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                source="workspace-provision",
            ),
            db=db,
        )
        if error:
            return None, error
        return [change.path for change in changes], None
