"""Creación y actualización de carpetas de área en Knowledge.

La carpeta y su ``index.md`` son parte del contrato canónico: no se crean
áreas sin índice, y un área existente no se sobrescribe en silencio.
"""

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.register.service import Service

from ...documents.areas import area_index_content, area_index_path, is_valid_area_slug
from ...documents.commit_index.coordinator import CommitCoordinator, MarkdownChange
from ...documents.commit_index.pipeline import (
    KnowledgeMarkdownIndexer,
    NullCommitIndexer,
    NullMarkdownIndexer,
)
from ...documents.commit_index.services import CommitIndexService
from ...documents.constants import CATEGORY_TYPES, KNOWLEDGE_SHARED_AREA, SCOPE_KNOWLEDGE
from ...documents.search.services import document_title, read_frontmatter
from ...documents.git.locator import RepositoryLocator
from ...documents.git.schemas import CommitContext
from ...documents.git.services import GitService
from ...documents.index.services import IndexService
from ..document.services import KnowledgeDocumentService
from ..embedding.services import KnowledgeEmbeddingService
from ..exceptions import ValidationFailedError
from .exceptions import AreaNotFoundError


class KnowledgeAreaFolderService(Service):
    """Materializa un área como carpeta Git con su ``index.md``."""

    def __init__(
        self,
        git: GitService | None = None,
        locator: RepositoryLocator | None = None,
    ) -> None:
        super().__init__()
        self._git = git
        self._locator = locator or RepositoryLocator()

    def _git_service(self) -> GitService:
        if self._git is not None:
            return self._git
        root = self._locator.resolve(self._locator.knowledge_ref())
        git = GitService(root, repo_id=self._locator.knowledge_ref())
        git.ensure_repository()
        return git

    def _coordinator(self, git: GitService, db) -> CommitCoordinator:
        if db is None:
            return CommitCoordinator(
                git=git,
                markdown_indexer=NullMarkdownIndexer(),
                commit_indexer=NullCommitIndexer(),
            )
        from core.lib.register.container import resolve

        return CommitCoordinator(
            git=git,
            markdown_indexer=KnowledgeMarkdownIndexer(
                IndexService(git),
                resolve(KnowledgeDocumentService),
                resolve(KnowledgeEmbeddingService),
            ),
            commit_indexer=CommitIndexService(),
        )

    def _validate(self, category: str, slug: str) -> None:
        if category not in CATEGORY_TYPES:
            raise ValidationFailedError(f"Unknown knowledge category: {category}")
        if slug == KNOWLEDGE_SHARED_AREA:
            raise ValidationFailedError("The shared area is provisioned automatically.")
        if not is_valid_area_slug(slug):
            raise ValidationFailedError("The area slug is not valid.")

    @handle_service_errors
    async def create_area_folder(
        self,
        category: str,
        slug: str,
        title: str,
        description: str,
        user_id: int = 0,
        db=None,
    ) -> ServiceResult[tuple[str, str, str]]:
        """Crea el índice o devuelve su metadata canónica para registrarlo."""
        self._validate(category, slug)
        git = self._git_service()
        path = area_index_path(category, slug)
        if git.exists(path):
            content = git.read(path)
            fields = read_frontmatter(content)
            if fields.get("type") != CATEGORY_TYPES[category]:
                return None, ValidationFailedError(
                    f"The existing area index must have type "
                    f"{CATEGORY_TYPES[category]}."
                )
            return (
                path,
                document_title(content, fallback=title),
                fields.get("description", description),
            ), None

        _, error = await self._coordinator(git, db).commit_content(
            scope=SCOPE_KNOWLEDGE,
            repo_ref=git.repo_id,
            workspace_id=None,
            changes=[
                MarkdownChange(
                    path, area_index_content(category, title, description)
                )
            ],
            git_message=f"Create knowledge area {category}/{slug}",
            context=CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                source="knowledge-area",
            ),
            db=db,
        )
        if error:
            return None, error
        return (path, title, description), None

    @handle_service_errors
    async def update_area_folder(
        self,
        category: str,
        slug: str,
        title: str,
        description: str,
        user_id: int = 0,
        db=None,
    ) -> ServiceResult[str]:
        """Actualiza el ``index.md`` de un área existente."""
        self._validate(category, slug)
        git = self._git_service()
        path = area_index_path(category, slug)
        if not git.exists(path):
            return None, AreaNotFoundError()

        _, error = await self._coordinator(git, db).commit_content(
            scope=SCOPE_KNOWLEDGE,
            repo_ref=git.repo_id,
            workspace_id=None,
            changes=[
                MarkdownChange(
                    path, area_index_content(category, title, description)
                )
            ],
            git_message=f"Update knowledge area {category}/{slug}",
            context=CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                source="knowledge-area",
            ),
            db=db,
        )
        if error:
            return None, error
        return path, None
