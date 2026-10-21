"""Repositorio del módulo de KnowledgeDocument.

Única capa que toca la base de Knowledge para el concepto
KnowledgeDocumentRef.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_knowledge_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .constants import INDEX_READY, SCOPE_KNOWLEDGE
from .models import KnowledgeDocumentRef
from .schemas import KnowledgeDocumentRead


class KnowledgeDocumentRepository(Repository):
    @injectable
    async def upsert_document_ref(
        self,
        path: str,
        area_id: int | None = None,
        workspace_id: int | None = None,
        git_repo_id: str = "",
        head_commit: str = "",
        content_hash: str = "",
        index_status: str = INDEX_READY,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> KnowledgeDocumentRead:
        stmt = select(KnowledgeDocumentRef).where(
            KnowledgeDocumentRef.scope == SCOPE_KNOWLEDGE,
            KnowledgeDocumentRef.path == path,
            KnowledgeDocumentRef.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            row = KnowledgeDocumentRef(
                scope=SCOPE_KNOWLEDGE,
                workspace_id=workspace_id,
                area_id=area_id,
                path=path,
                git_repo_id=git_repo_id,
                head_commit=head_commit,
                content_hash=content_hash,
                index_status=index_status,
            )
        else:
            row.area_id = area_id if area_id is not None else row.area_id
            row.workspace_id = (
                workspace_id if workspace_id is not None else row.workspace_id
            )
            row.git_repo_id = git_repo_id or row.git_repo_id
            row.head_commit = head_commit or row.head_commit
            row.content_hash = content_hash or row.content_hash
            row.index_status = index_status
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_document_ref(
        self,
        document_id: int,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> Optional[KnowledgeDocumentRead]:
        row = await KnowledgeDocumentRef.find_one(db, document_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def get_by_path(
        self,
        path: str,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> Optional[KnowledgeDocumentRead]:
        stmt = select(KnowledgeDocumentRef).where(
            KnowledgeDocumentRef.scope == SCOPE_KNOWLEDGE,
            KnowledgeDocumentRef.path == path,
            KnowledgeDocumentRef.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_documents(
        self,
        area_id: int | None = None,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> list[KnowledgeDocumentRead]:
        stmt = select(KnowledgeDocumentRef).where(
            KnowledgeDocumentRef.scope == SCOPE_KNOWLEDGE,
            KnowledgeDocumentRef.is_deleted.is_(False),
        )
        if area_id is not None:
            stmt = stmt.where(KnowledgeDocumentRef.area_id == area_id)
        rows = (await db.execute(stmt.order_by(KnowledgeDocumentRef.path))).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def update_index_status(
        self,
        document_id: int,
        index_status: str,
        db: AsyncSession = Depends(get_async_knowledge_db),
    ) -> Optional[KnowledgeDocumentRead]:
        row = await KnowledgeDocumentRef.find_one(db, document_id)
        if row is None:
            return None
        row.index_status = index_status
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row) -> KnowledgeDocumentRead:
        return KnowledgeDocumentRead(
            id=row.id,
            scope=row.scope,
            workspace_id=row.workspace_id,
            area_id=row.area_id,
            path=row.path,
            git_repo_id=row.git_repo_id,
            head_commit=row.head_commit,
            content_hash=row.content_hash,
            index_status=row.index_status,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
