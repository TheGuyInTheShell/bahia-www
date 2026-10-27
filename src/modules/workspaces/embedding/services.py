"""Service: índice de embeddings del Workspace.

El índice es derivado. Si la indexación falla después de un commit válido,
el documento permanece committed y el índice queda ``stale``: reindexar
requiere una petición explícita. Nunca se anuncian resultados semánticos
frescos antes de estar indexados.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..authorization.services import AuthorizationService
from ..document.exceptions import DocumentNotFoundError
from ..document.repository import DocumentRepository
from .constants import EMBEDDING_READY
from .repository import EmbeddingRepository
from .schemas import EmbeddingRead


@Repositories(EmbeddingRepository, DocumentRepository)
@Services(AuthorizationService)
class EmbeddingService(Service):
    EmbeddingRepository: EmbeddingRepository
    DocumentRepository: DocumentRepository
    AuthorizationService: AuthorizationService

    @injectable
    @handle_service_errors
    async def mark_all_stale(
        self, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[int]:
        """Invalidate old vectors until an explicit indexing operation replaces them."""
        changed = await self.EmbeddingRepository.mark_all_stale(db=db)
        return changed, None

    @injectable
    @handle_service_errors
    async def index_document(
        self,
        document_ref_id: int,
        content_hash: str,
        chunks: list[dict],
        model_id: str,
        model_version: str,
        dimensions: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[EmbeddingRead]]:
        """Reescribe los vectores de un documento tras su commit.

        La operación es síncrona: si falla, el documento sigue committed y
        el índice queda ``stale``.
        """
        document = await self.DocumentRepository.get_document_ref(
            document_ref_id, db=db
        )
        if document is None:
            return None, DocumentNotFoundError()

        written = await self.EmbeddingRepository.replace_for_document(
            document_ref_id=document_ref_id,
            content_hash=content_hash,
            chunks=chunks,
            model_id=model_id,
            model_version=model_version,
            dimensions=dimensions,
            db=db,
        )
        await self.DocumentRepository.update_index_status(
            document_ref_id, "ready", db=db
        )
        return written, None

    @injectable
    @handle_service_errors
    async def list_embeddings(
        self,
        document_ref_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[EmbeddingRead]]:
        """Vectores vigentes de un documento."""
        embeddings = await self.EmbeddingRepository.get_by_document(
            document_ref_id, db=db
        )
        return [
            embedding for embedding in embeddings if embedding.status == EMBEDDING_READY
        ], None
