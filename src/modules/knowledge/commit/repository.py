"""Repositorio de la operación de commit a Knowledge.

Única capa que toca la base de datos para el estado del flujo de commit.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import KnowledgeCommitOperation
from .schemas import CommitOperationState


class KnowledgeCommitOperationRepository(Repository):
    @injectable
    async def get_by_operation_id(
        self,
        user_id: int,
        operation_id: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[CommitOperationState]:
        stmt = select(KnowledgeCommitOperation).where(
            KnowledgeCommitOperation.user_id == user_id,
            KnowledgeCommitOperation.operation_id == operation_id,
            KnowledgeCommitOperation.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def create(
        self,
        user_id: int,
        operation_id: str,
        content: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[CommitOperationState]:
        row = KnowledgeCommitOperation(
            user_id=user_id,
            operation_id=operation_id,
            content=content,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def update(
        self,
        row_id: int,
        data: dict,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[CommitOperationState]:
        row = await KnowledgeCommitOperation.find_one(db, row_id)
        if row is None:
            return None
        for field, value in data.items():
            setattr(row, field, value)
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row) -> CommitOperationState:
        return CommitOperationState(
            id=row.id,
            user_id=row.user_id,
            operation_id=row.operation_id,
            status=row.status,
            needs=row.needs,
            content=row.content,
            prepared_content=row.prepared_content,
            document_type=row.document_type,
            category=row.category,
            area=row.area,
            type_confidence=row.type_confidence,
            area_confidence=row.area_confidence,
            normalized=row.normalized,
            model=row.model,
            path=row.path,
            commit_sha=row.commit_sha,
            failure_code=row.failure_code,
        )
