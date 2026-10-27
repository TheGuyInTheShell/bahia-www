"""Provisión del corpus inicial de un Workspace.

Cada Workspace nace con las seis categorías y el área transversal
``shared``. La operación es idempotente: repetirla no crea commits vacíos.
"""

from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.register.service import Service

from ...documents.areas import area_index_content, area_index_path
from ...documents.constants import KNOWLEDGE_SHARED_AREA, WORKSPACE_CATEGORIES
from ...documents.git.locator import RepositoryLocator
from ...documents.git.schemas import CommitContext
from ...documents.git.services import GitService


class WorkspaceCorpusProvisioner(Service):
    """Crea el repositorio y las carpetas base de un Workspace."""

    def __init__(self, locator: RepositoryLocator | None = None) -> None:
        super().__init__()
        self._locator = locator or RepositoryLocator()

    @handle_service_errors
    async def provision(
        self,
        repo_ref: str,
        title: str,
        user_id: int = 0,
    ) -> ServiceResult[list[str]]:
        """Crea las seis categorías con su índice ``shared`` si faltan."""
        root = self._locator.resolve(repo_ref)
        git = GitService(root, repo_id=repo_ref)
        git.ensure_repository()

        changed: list[str] = []
        for category in WORKSPACE_CATEGORIES:
            index_path = area_index_path(category, KNOWLEDGE_SHARED_AREA)
            if git.exists(index_path):
                continue
            git.write_atomic(
                index_path,
                area_index_content(
                    category,
                    f"{title} · {category}",
                    f"Contenido transversal de {category} del workspace.",
                ),
            )
            changed.append(index_path)

        if changed:
            git.commit(
                changed,
                "Provision workspace corpus",
                CommitContext(
                    user_id=user_id,
                    user_label=str(user_id),
                    source="workspace-provision",
                ),
            )
        return changed, None
