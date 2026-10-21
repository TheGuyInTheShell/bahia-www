"""Repositorio del módulo de KnowledgeRelation.

Única capa que toca la base de Knowledge para el concepto
KnowledgeRelation.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_knowledge_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import KnowledgeRelation
from .schemas import KnowledgeRelationRead


class KnowledgeRelationRepository(Repository):
    @injectable
    async def create_relation(
        self,
        from_document_ref_id: int,
        to_document_ref_id: int,
        relation_type: str,
        created_by_user_id: int,
        source_workspace_id: int | None = None,
        source_commit: str | None = None,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> KnowledgeRelationRead:
        row = KnowledgeRelation(
            from_document_ref_id=from_document_ref_id,
            to_document_ref_id=to_document_ref_id,
            relation_type=relation_type,
            source_workspace_id=source_workspace_id,
            source_commit=source_commit,
            created_by_user_id=created_by_user_id,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def list_relations(
        self,
        document_ref_id: int | None = None,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> list[KnowledgeRelationRead]:
        stmt = select(KnowledgeRelation).where(
            KnowledgeRelation.is_deleted.is_(False),
        )
        if document_ref_id is not None:
            stmt = stmt.where(
                (KnowledgeRelation.from_document_ref_id == document_ref_id)
                | (KnowledgeRelation.to_document_ref_id == document_ref_id)
            )
        rows = (await db.execute(stmt.order_by(KnowledgeRelation.id))).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def get_relation(
        self,
        relation_id: int,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> Optional[KnowledgeRelationRead]:
        row = await KnowledgeRelation.find_one(db, relation_id)
        if row is None:
            return None
        return self._to_schema(row)

    def _to_schema(self, row) -> KnowledgeRelationRead:
        return KnowledgeRelationRead(
            id=row.id,
            from_document_ref_id=row.from_document_ref_id,
            to_document_ref_id=row.to_document_ref_id,
            relation_type=row.relation_type,
            source_workspace_id=row.source_workspace_id,
            source_commit=row.source_commit,
            created_by_user_id=row.created_by_user_id,
            created_at=row.created_at,
        )
