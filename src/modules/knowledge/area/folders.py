"""Creación y actualización de carpetas de área en Knowledge.

La carpeta y su ``index.md`` son parte del contrato canónico: no se crean
áreas sin índice, y un área existente no se sobrescribe en silencio.
"""

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.register.service import Service

from ...documents.areas import area_index_content, area_index_path, is_valid_area_slug
from ...documents.constants import CATEGORY_TYPES, KNOWLEDGE_SHARED_AREA
from ...documents.git.locator import RepositoryLocator
from ...documents.git.schemas import CommitContext
from ...documents.git.services import GitService
from ..exceptions import ValidationFailedError
from .exceptions import AreaAlreadyExistsError, AreaNotFoundError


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
    ) -> ServiceResult[str]:
        """Crea la carpeta, su índice y un commit por la operación."""
        self._validate(category, slug)
        git = self._git_service()
        path = area_index_path(category, slug)
        if git.exists(path):
            return None, AreaAlreadyExistsError()

        git.write_atomic(path, area_index_content(category, title, description))
        git.commit(
            [path],
            f"Create knowledge area {category}/{slug}",
            CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                source="knowledge-area",
            ),
        )
        return path, None

    @handle_service_errors
    async def update_area_folder(
        self,
        category: str,
        slug: str,
        title: str,
        description: str,
        user_id: int = 0,
    ) -> ServiceResult[str]:
        """Actualiza el ``index.md`` de un área existente."""
        self._validate(category, slug)
        git = self._git_service()
        path = area_index_path(category, slug)
        if not git.exists(path):
            return None, AreaNotFoundError()

        git.write_atomic(path, area_index_content(category, title, description))
        git.commit(
            [path],
            f"Update knowledge area {category}/{slug}",
            CommitContext(
                user_id=user_id,
                user_label=str(user_id),
                source="knowledge-area",
            ),
        )
        return path, None
