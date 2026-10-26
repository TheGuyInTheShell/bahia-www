"""Repositorio del módulo de Embedding.

Única capa que toca la base de Workspaces para el concepto Embedding.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .constants import EMBEDDING_READY, EMBEDDING_STALE
from .models import Embedding
from .schemas import EmbeddingRead


class EmbeddingRepository(Repository):
    @injectable
    async def mark_all_stale(
        self,
        db: AsyncSession = Depends(get_async_db),
    ) -> int:
        """Invalidate every active vector after a global model identity change."""
        result = await db.execute(
            update(Embedding)
            .where(
                Embedding.is_deleted.is_(False),
                Embedding.status == EMBEDDING_READY,
            )
            .values(status=EMBEDDING_STALE)
        )
        return result.rowcount or 0

    @injectable
    async def replace_for_document(
        self,
        document_ref_id: int,
        content_hash: str,
        chunks: list[dict],
        model_id: str,
        model_version: str,
        dimensions: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[EmbeddingRead]:
        """Reemplaza los vectores de un documento por los del commit vigente.

        Los vectores de la versión anterior dejan de ser válidos: se
        eliminan y se escriben los nuevos, de modo que una consulta nunca
        mezcla dimensiones ni versiones incompatibles.
        """
        stmt = select(Embedding).where(
            Embedding.document_ref_id == document_ref_id,
            Embedding.is_deleted.is_(False),
        )
        existing = (await db.execute(stmt)).scalars().all()
        for row in existing:
            row.is_deleted = True
            await row.save(db)

        written: list[EmbeddingRead] = []
        for chunk in chunks:
            row = Embedding(
                document_ref_id=document_ref_id,
                content_hash=content_hash,
                chunk_id=chunk["chunk_id"],
                chunk_text_hash=chunk["chunk_text_hash"],
                model_id=model_id,
                model_version=model_version,
                dimensions=dimensions,
                vector=list(chunk["vector"]),
                status=EMBEDDING_READY,
            )
            await row.save(db)
            written.append(self._to_schema(row))
        return written

    @injectable
    async def get_by_document(
        self,
        document_ref_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[EmbeddingRead]:
        stmt = select(Embedding).where(
            Embedding.document_ref_id == document_ref_id,
            Embedding.is_deleted.is_(False),
        )
        rows = (await db.execute(stmt.order_by(Embedding.chunk_id))).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def get_by_id(
        self,
        embedding_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[EmbeddingRead]:
        row = await Embedding.find_one(db, embedding_id)
        if row is None:
            return None
        return self._to_schema(row)

    def _to_schema(self, row) -> EmbeddingRead:
        return EmbeddingRead(
            id=row.id,
            document_ref_id=row.document_ref_id,
            content_hash=row.content_hash,
            chunk_id=row.chunk_id,
            chunk_text_hash=row.chunk_text_hash,
            model_id=row.model_id,
            model_version=row.model_version,
            dimensions=row.dimensions,
            status=row.status,
        )
