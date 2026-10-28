"""Service: referencias documentales del Workspace.

La base guarda referencias, no contenido: el Markdown canónico vive en el
repositorio Git del workspace. Este service mantiene la correspondencia
entre ruta, commit vigente, hash de contenido y estado del índice.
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
from ..embedding.services import EmbeddingService
from .constants import INDEX_READY, INDEX_STALE
from .exceptions import DocumentNotFoundError
from .repository import DocumentRepository
from .schemas import DocumentRefRead
from ...documents.git.locator import RepositoryLocator
from ...documents.git.services import GitService
from ...documents.index.services import IndexService
from ...documents.search.schemas import DocumentSummary


@Repositories(DocumentRepository)
@Services(AuthorizationService, EmbeddingService)
class DocumentRefService(Service):
    DocumentRepository: DocumentRepository
    AuthorizationService: AuthorizationService
    EmbeddingService: EmbeddingService

    @injectable
    @handle_service_errors
    async def list_documents(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[DocumentRefRead]]:
        """Referencias visibles para un miembro autorizado."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        documents = await self.DocumentRepository.list_documents(workspace_id, db=db)
        return documents, None

    @injectable
    @handle_service_errors
    async def get_document(
        self,
        workspace_id: int,
        user_id: int,
        document_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[DocumentRefRead]:
        """Referencia de un documento. No visible sin membresía."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        document = await self.DocumentRepository.get_document_ref(document_id, db=db)
        if document is None or document.workspace_id != workspace_id:
            return None, DocumentNotFoundError()
        return document, None

    @injectable
    @handle_service_errors
    async def record_commit(
        self,
        workspace_id: int,
        path: str,
        git_repo_id: str,
        head_commit: str,
        content_hash: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[DocumentRefRead]:
        """Registra el commit vigente de un documento.

        El documento queda con índice ``stale`` hasta que la indexación
        termine: un fallo de embeddings nunca revierte un commit.
        """
        document = await self.DocumentRepository.upsert_document_ref(
            workspace_id=workspace_id,
            path=path,
            git_repo_id=git_repo_id,
            head_commit=head_commit,
            content_hash=content_hash,
            index_status=INDEX_STALE,
            db=db,
        )
        return document, None

    @injectable
    @handle_service_errors
    async def mark_indexed(
        self,
        document_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[DocumentRefRead]:
        """Marca el índice del documento como vigente."""
        document = await self.DocumentRepository.update_index_status(
            document_id, INDEX_READY, db=db
        )
        if document is None:
            return None, DocumentNotFoundError()
        return document, None

    @injectable
    @handle_service_errors
    async def mark_stale(
        self,
        document_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[DocumentRefRead]:
        """Marca el índice del documento como desactualizado."""
        document = await self.DocumentRepository.update_index_status(
            document_id, INDEX_STALE, db=db
        )
        if document is None:
            return None, DocumentNotFoundError()
        return document, None

    @injectable
    @handle_service_errors
    async def reindex_document(
        self,
        workspace_id: int,
        user_id: int,
        document_id: int,
        index_service=None,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[dict]:
        """Reindexa un documento cuyo índice quedó desactualizado.

        La reindexación es una petición explícita: nunca ocurre como
        efecto colateral de otra operación.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error

        document = await self.DocumentRepository.get_document_ref(document_id, db=db)
        if document is None or document.workspace_id != workspace_id:
            return None, DocumentNotFoundError()

        root = RepositoryLocator().resolve(document.git_repo_id)
        git = GitService(root, repo_id=document.git_repo_id)
        if not git.exists(document.path):
            return None, DocumentNotFoundError()
        content = git.read(document.path)
        index_service = index_service or IndexService(git)

        content_hash = index_service.content_hash(content)
        summary = DocumentSummary(
            id=str(document.id),
            path=document.path,
            title=document.path,
            head_commit=document.head_commit,
            content_hash=content_hash,
            index_status=document.index_status,
        )
        prepared = await index_service.prepare_markdown(summary, content)

        if prepared.ready:
            _, error = await self.EmbeddingService.index_document(
                document_ref_id=document.id,
                content_hash=prepared.content_hash,
                chunks=[
                    {
                        "chunk_id": chunk["chunk_id"],
                        "chunk_text_hash": chunk["chunk_text_hash"],
                        "vector": list(chunk["vector"]),
                    }
                    for chunk in prepared.chunks
                ],
                model_id=prepared.model_id,
                model_version=prepared.model_version,
                dimensions=prepared.dimensions,
                db=db,
            )
            if error:
                return None, error
            await self.DocumentRepository.update_index_status(
                document_id, INDEX_READY, db=db
            )

        return {
            "document_id": document.id,
            "status": prepared.status,
            "model_id": prepared.model_id,
            "model_version": prepared.model_version,
            "chunks": len(prepared.chunks),
            "reason_codes": list(prepared.reason_codes),
        }, None
