"""Búsqueda en el alcance autorizado.

La búsqueda nunca amplía el alcance: solo se recuperan documentos que el
usuario puede ver. Cada fragmento lleva su procedencia —ruta, commit y
referencia estable— para que el origen sea reconstruible.

El corpus canónico vive en Git, así que el buscador se engancha desde el
arranque: el service no conoce el repositorio, solo el contrato de
búsqueda.
"""

from typing import Protocol, Sequence

from core.lib.decorators.exceptions import ServiceResult
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...documents.constants import WORKSPACE_CATEGORIES
from ...documents.search.schemas import SearchHit as DocumentSearchHit
from ..authorization.services import AuthorizationService
from ..document.repository import DocumentRepository
from ..exceptions import ValidationFailedError
from .schemas import SearchHitRead


class CorpusSearcher(Protocol):
    """Contrato del buscador sobre el corpus canónico."""

    def __call__(
        self,
        query: str,
        prefix: str = "",
        limit: int = 10,
        prefixes: Sequence[str] | None = None,
    ) -> list[DocumentSearchHit]: ...


@Repositories(DocumentRepository)
@Services(AuthorizationService)
class SearchService(Service):
    """Recupera fragmentos del workspace con su fuente."""

    DocumentRepository: DocumentRepository
    AuthorizationService: AuthorizationService

    def __init__(self) -> None:
        super().__init__()
        self._searcher: CorpusSearcher | None = None

    def set_searcher(self, searcher: CorpusSearcher) -> None:
        """Engancha el buscador sobre el corpus canónico."""
        self._searcher = searcher

    @property
    def searcher(self) -> CorpusSearcher | None:
        return self._searcher

    @injectable
    async def search(
        self,
        workspace_id: int,
        user_id: int,
        query: str,
        area: str | None = None,
        limit: int = 10,
        db=None,
    ) -> ServiceResult[list[SearchHitRead]]:
        """Busca fragmentos visibles para el usuario.

        Devuelve la lista de resultados y un error de dominio, si lo hay.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error

        searcher = self._searcher
        if searcher is None:
            return None, ValidationFailedError("No corpus search is configured.")

        area_slug = (area or "").strip()
        prefixes = (
            tuple(f"{category}/{area_slug}" for category in WORKSPACE_CATEGORIES)
            if area_slug
            else None
        )
        hits = searcher(query, prefix=area_slug, limit=limit, prefixes=prefixes)
        return [
            SearchHitRead(
                reference=hit.reference,
                path=hit.path,
                commit=hit.commit,
                excerpt=hit.excerpt,
                score=hit.score,
                document_id=hit.document_id,
                scope="workspace",
            )
            for hit in hits
        ], None
