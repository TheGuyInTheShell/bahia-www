"""Service: índice de embeddings del corpus global.

El índice es derivado. Si la indexación falla después de una promoción
válida, el documento permanece committed y el índice queda ``stale``.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_knowledge_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from ..document.exceptions import KnowledgeDocumentNotFoundError
from ..document.repository import KnowledgeDocumentRepository
from .repository import KnowledgeEmbeddingRepository
from .schemas import KnowledgeEmbeddingRead


@Repositories(KnowledgeEmbeddingRepository, KnowledgeDocumentRepository)
class KnowledgeEmbeddingService(Service):
    KnowledgeEmbeddingRepository: KnowledgeEmbeddingRepository
    KnowledgeDocumentRepository: KnowledgeDocumentRepository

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
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[list[KnowledgeEmbeddingRead]]:
        """Reescribe los vectores de un documento global tras su commit."""
        document = await self.KnowledgeDocumentRepository.get_document_ref(
            document_ref_id, db=db
        )
        if document is None:
            return None, KnowledgeDocumentNotFoundError()

        written = await self.KnowledgeEmbeddingRepository.replace_for_document(
            document_ref_id=document_ref_id,
            content_hash=content_hash,
            chunks=chunks,
            model_id=model_id,
            model_version=model_version,
            dimensions=dimensions,
            db=db,
        )
        await self.KnowledgeDocumentRepository.update_index_status(
            document_ref_id, "ready", db=db
        )
        return written, None

    @injectable
    @handle_service_errors
    async def list_embeddings(
        self,
        document_ref_id: int,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[list[KnowledgeEmbeddingRead]]:
        """Vectores vigentes de un documento global."""
        embeddings = await self.KnowledgeEmbeddingRepository.get_by_document(
            document_ref_id, db=db
        )
        return embeddings, None
