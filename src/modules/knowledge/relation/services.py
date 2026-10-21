"""Service: procedencia entre documentos de Knowledge.

Una promoción deja rastro: qué documento global viene de qué documento de
workspace y de qué commit. La relación no reemplaza el historial de Git, lo
referencia.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_knowledge_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from .repository import KnowledgeRelationRepository
from .schemas import KnowledgeRelationRead, KnowledgeRelationWrite


@Repositories(KnowledgeRelationRepository)
class KnowledgeRelationService(Service):
    KnowledgeRelationRepository: KnowledgeRelationRepository

    @injectable
    @handle_service_errors
    async def create_relation(
        self,
        created_by_user_id: int,
        payload: KnowledgeRelationWrite,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[KnowledgeRelationRead]:
        """Registra la procedencia entre dos documentos."""
        relation = await self.KnowledgeRelationRepository.create_relation(
            from_document_ref_id=payload.from_document_ref_id,
            to_document_ref_id=payload.to_document_ref_id,
            relation_type=payload.relation_type,
            created_by_user_id=created_by_user_id,
            source_workspace_id=payload.source_workspace_id,
            source_commit=payload.source_commit,
            db=db,
        )
        return relation, None

    @injectable
    @handle_service_errors
    async def list_relations(
        self,
        document_ref_id: int | None = None,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> ServiceResult[list[KnowledgeRelationRead]]:
        """Relaciones de un documento, en cualquier dirección."""
        relations = await self.KnowledgeRelationRepository.list_relations(
            document_ref_id=document_ref_id, db=db
        )
        return relations, None
