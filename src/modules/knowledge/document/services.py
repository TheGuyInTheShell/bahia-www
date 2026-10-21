"""Service: documentos del corpus global.

Referencias al Markdown canónico del repositorio de Knowledge. El contenido
vive en Git; aquí solo hay ruta, commit, hash y estado del índice.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_knowledge_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from .exceptions import KnowledgeDocumentNotFoundError
from .repository import KnowledgeDocumentRepository
from .schemas import KnowledgeDocumentRead


@Repositories(KnowledgeDocumentRepository)
class KnowledgeDocumentService(Service):
    KnowledgeDocumentRepository: KnowledgeDocumentRepository

    @injectable
    @handle_service_errors
    async def list_documents(
        self,
        area_id: int | None = None,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[list[KnowledgeDocumentRead]]:
        """Documentos globales, opcionalmente filtrados por área."""
        documents = await self.KnowledgeDocumentRepository.list_documents(
            area_id=area_id, db=db
        )
        return documents, None

    @injectable
    @handle_service_errors
    async def get_document(
        self,
        document_id: int,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[KnowledgeDocumentRead]:
        document = await self.KnowledgeDocumentRepository.get_document_ref(
            document_id, db=db
        )
        if document is None:
            return None, KnowledgeDocumentNotFoundError()
        return document, None

    @injectable
    @handle_service_errors
    async def record_commit(
        self,
        path: str,
        area_id: int | None,
        git_repo_id: str,
        head_commit: str,
        content_hash: str,
        source_workspace_id: int | None = None,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[KnowledgeDocumentRead]:
        """Registra el commit vigente de un documento global.

        Tras una promoción el documento queda con índice ``stale`` hasta que
        la indexación termine.
        """
        document = await self.KnowledgeDocumentRepository.upsert_document_ref(
            path=path,
            area_id=area_id,
            workspace_id=source_workspace_id,
            git_repo_id=git_repo_id,
            head_commit=head_commit,
            content_hash=content_hash,
            index_status="stale",
            db=db,
        )
        return document, None
