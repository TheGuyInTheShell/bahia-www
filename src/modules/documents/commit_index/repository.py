"""Repositorio del índice de commits.

Única capa que toca la base para ``CommitIndexRecord`` y
``CommitIndexEmbedding``. Devuelve schemas Pydantic, nunca modelos ORM.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from ..constants import INDEX_READY
from .constants import COMMIT_INDEX_STALE
from .models import CommitIndexEmbedding, CommitIndexRecord
from .schemas import CommitIndexEmbeddingRead, CommitIndexRecordRead


class CommitIndexRepository(Repository):
    """Persistencia de los registros memo/diff y sus vectores."""

    @injectable
    async def upsert_record(
        self,
        repo_ref: str,
        commit_sha: str,
        scope: str,
        kind: str,
        content_md: str,
        content_hash: str,
        operation_id: str = "",
        workspace_id: int | None = None,
        categories: list[str] | None = None,
        areas: list[str] | None = None,
        paths: list[str] | None = None,
        author_user_id: int = 0,
        actor_profile_id: int | None = None,
        index_status: str = INDEX_READY,
        db: AsyncSession = Depends(get_async_db),
    ) -> CommitIndexRecordRead:
        """Crea o actualiza el registro identificado por repo, SHA y tipo."""
        row = await self._find_record(repo_ref, commit_sha, kind, db)
        if row is None:
            row = CommitIndexRecord(
                repo_ref=repo_ref,
                commit_sha=commit_sha,
                scope=scope,
                kind=kind,
                content_md=content_md,
                content_hash=content_hash,
                operation_id=operation_id,
                workspace_id=workspace_id,
                categories=list(categories or []),
                areas=list(areas or []),
                paths=list(paths or []),
                author_user_id=author_user_id,
                actor_profile_id=actor_profile_id,
                index_status=index_status,
            )
            await row.save(db)
            return self._to_schema(row)

        row.content_md = content_md
        row.content_hash = content_hash
        row.scope = scope
        row.workspace_id = workspace_id
        row.operation_id = operation_id
        row.categories = list(categories or [])
        row.areas = list(areas or [])
        row.paths = list(paths or [])
        row.author_user_id = author_user_id
        row.actor_profile_id = actor_profile_id
        row.index_status = index_status
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_by_commit(
        self,
        repo_ref: str,
        commit_sha: str,
        kind: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[CommitIndexRecordRead]:
        row = await self._find_record(repo_ref, commit_sha, kind, db)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_by_commit(
        self,
        repo_ref: str,
        commit_sha: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[CommitIndexRecordRead]:
        stmt = select(CommitIndexRecord).where(
            CommitIndexRecord.repo_ref == repo_ref,
            CommitIndexRecord.commit_sha == commit_sha,
            CommitIndexRecord.is_deleted.is_(False),
        )
        rows = (await db.execute(stmt.order_by(CommitIndexRecord.kind))).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def list_embeddings(
        self,
        record_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[CommitIndexEmbeddingRead]:
        stmt = (
            select(CommitIndexEmbedding, CommitIndexRecord)
            .join(CommitIndexRecord, CommitIndexRecord.id == CommitIndexEmbedding.record_id)
            .where(
                CommitIndexEmbedding.record_id == record_id,
                CommitIndexEmbedding.is_deleted.is_(False),
            )
        )
        rows = (await db.execute(stmt.order_by(CommitIndexEmbedding.chunk_id))).all()
        return [self._to_embedding_schema(emb, rec) for emb, rec in rows]

    @injectable
    async def replace_embeddings(
        self,
        record_id: int,
        content_hash: str,
        chunks: list[dict],
        model_id: str,
        model_version: str,
        dimensions: int,
        status: str = INDEX_READY,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[CommitIndexEmbeddingRead]:
        """Sustituye los vectores del registro por los del contenido vigente.

        Los vectores anteriores dejan de ser válidos: se eliminan para que
        una consulta nunca mezcle versiones ni dimensiones incompatibles.
        """
        await db.execute(
            delete(CommitIndexEmbedding).where(
                CommitIndexEmbedding.record_id == record_id
            )
        )
        for chunk in chunks:
            row = CommitIndexEmbedding(
                record_id=record_id,
                content_hash=content_hash,
                chunk_id=chunk["chunk_id"],
                chunk_text_hash=chunk["chunk_text_hash"],
                model_id=model_id,
                model_version=model_version,
                dimensions=dimensions,
                vector=list(chunk["vector"]),
                status=status,
            )
            await row.save(db)
        return await self.list_embeddings(record_id, db=db)

    @injectable
    async def list_ready_embeddings(
        self,
        scope: str,
        workspace_id: int | None,
        model_id: str,
        model_version: str,
        dimensions: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[CommitIndexEmbeddingRead]:
        """Fragmentos buscables del scope con identidad de modelo exacta."""
        stmt = (
            select(CommitIndexEmbedding, CommitIndexRecord)
            .join(CommitIndexRecord, CommitIndexRecord.id == CommitIndexEmbedding.record_id)
            .where(
                CommitIndexRecord.scope == scope,
                CommitIndexRecord.index_status == INDEX_READY,
                CommitIndexEmbedding.status == INDEX_READY,
                CommitIndexEmbedding.model_id == model_id,
                CommitIndexEmbedding.model_version == model_version,
                CommitIndexEmbedding.dimensions == dimensions,
                CommitIndexRecord.is_deleted.is_(False),
                CommitIndexEmbedding.is_deleted.is_(False),
            )
        )
        if workspace_id is None:
            stmt = stmt.where(CommitIndexRecord.workspace_id.is_(None))
        else:
            stmt = stmt.where(CommitIndexRecord.workspace_id == workspace_id)
        rows = (await db.execute(stmt)).all()
        return [self._to_embedding_schema(emb, rec) for emb, rec in rows]

    @injectable
    async def update_status(
        self,
        record_id: int,
        status: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> None:
        await db.execute(
            update(CommitIndexRecord)
            .where(CommitIndexRecord.id == record_id)
            .values(index_status=status)
        )
        await db.commit()

    @injectable
    async def mark_scope_stale(
        self,
        scope: str,
        workspace_id: int | None,
        db: AsyncSession = Depends(get_async_db),
    ) -> int:
        stmt = (
            update(CommitIndexRecord)
            .where(
                CommitIndexRecord.scope == scope,
                CommitIndexRecord.index_status == INDEX_READY,
                CommitIndexRecord.is_deleted.is_(False),
            )
            .values(index_status=COMMIT_INDEX_STALE)
        )
        if workspace_id is None:
            stmt = stmt.where(CommitIndexRecord.workspace_id.is_(None))
        else:
            stmt = stmt.where(CommitIndexRecord.workspace_id == workspace_id)
        result = await db.execute(stmt)
        await db.commit()
        return result.rowcount or 0

    async def _find_record(
        self,
        repo_ref: str,
        commit_sha: str,
        kind: str,
        db: AsyncSession,
    ) -> CommitIndexRecord | None:
        stmt = select(CommitIndexRecord).where(
            CommitIndexRecord.repo_ref == repo_ref,
            CommitIndexRecord.commit_sha == commit_sha,
            CommitIndexRecord.kind == kind,
            CommitIndexRecord.is_deleted.is_(False),
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    def _to_schema(self, row: CommitIndexRecord) -> CommitIndexRecordRead:
        return CommitIndexRecordRead(
            id=row.id,
            commit_sha=row.commit_sha,
            kind=row.kind,
            scope=row.scope,
            repo_ref=row.repo_ref,
            workspace_id=row.workspace_id,
            operation_id=row.operation_id,
            categories=list(row.categories or []),
            areas=list(row.areas or []),
            content_md=row.content_md,
            content_hash=row.content_hash,
            paths=list(row.paths or []),
            author_user_id=row.author_user_id,
            actor_profile_id=row.actor_profile_id,
            index_status=row.index_status,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _to_embedding_schema(
        self, embedding: CommitIndexEmbedding, record: CommitIndexRecord
    ) -> CommitIndexEmbeddingRead:
        return CommitIndexEmbeddingRead(
            id=embedding.id,
            record_id=embedding.record_id,
            chunk_id=embedding.chunk_id,
            chunk_text_hash=embedding.chunk_text_hash,
            content_hash=embedding.content_hash,
            model_id=embedding.model_id,
            model_version=embedding.model_version,
            dimensions=embedding.dimensions,
            vector=list(embedding.vector or []),
            status=embedding.status,
            commit_sha=record.commit_sha,
            kind=record.kind,
            scope=record.scope,
            repo_ref=record.repo_ref,
            workspace_id=record.workspace_id,
            content_md=record.content_md,
            paths=list(record.paths or []),
        )
