"""Repositorio del módulo de KnowledgeEmbedding.

Única capa que toca la base de Knowledge para el concepto
KnowledgeEmbedding.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .constants import EMBEDDING_READY
from .models import KnowledgeEmbedding
from .schemas import KnowledgeEmbeddingRead
from ..document.constants import INDEX_READY
from ..document.models import KnowledgeDocumentRef
from ...documents.search.schemas import IndexedChunk


class KnowledgeEmbeddingRepository(Repository):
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
    ) -> list[KnowledgeEmbeddingRead]:
        """Reemplaza los vectores de un documento por los del commit vigente.

        Los vectores anteriores dejan de ser válidos: una consulta nunca
        mezcla dimensiones ni versiones incompatibles.
        """
        stmt = select(KnowledgeEmbedding).where(
            KnowledgeEmbedding.document_ref_id == document_ref_id,
            KnowledgeEmbedding.is_deleted.is_(False),
        )
        existing = (await db.execute(stmt)).scalars().all()
        for row in existing:
            row.is_deleted = True
            await row.save(db)

        written: list[KnowledgeEmbeddingRead] = []
        for chunk in chunks:
            row = KnowledgeEmbedding(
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
    ) -> list[KnowledgeEmbeddingRead]:
        stmt = select(KnowledgeEmbedding).where(
            KnowledgeEmbedding.document_ref_id == document_ref_id,
            KnowledgeEmbedding.is_deleted.is_(False),
        )
        rows = (
            (await db.execute(stmt.order_by(KnowledgeEmbedding.chunk_id))).scalars().all()
        )
        return [self._to_schema(row) for row in rows]

    @injectable
    async def get_by_id(
        self,
        embedding_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[KnowledgeEmbeddingRead]:
        row = await KnowledgeEmbedding.find_one(db, embedding_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_ready_chunks(
        self,
        model_id: str,
        model_version: str,
        dimensions: int,
        area: str | None = None,
        category: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[IndexedChunk]:
        """Fragmentos buscables del corpus global con identidad exacta."""
        stmt = (
            select(KnowledgeEmbedding, KnowledgeDocumentRef)
            .join(
                KnowledgeDocumentRef,
                KnowledgeDocumentRef.id == KnowledgeEmbedding.document_ref_id,
            )
            .where(
                KnowledgeEmbedding.status == EMBEDDING_READY,
                KnowledgeEmbedding.is_deleted.is_(False),
                KnowledgeEmbedding.model_id == model_id,
                KnowledgeEmbedding.model_version == model_version,
                KnowledgeEmbedding.dimensions == dimensions,
                KnowledgeDocumentRef.index_status == INDEX_READY,
                KnowledgeDocumentRef.is_deleted.is_(False),
            )
        )
        rows = (await db.execute(stmt)).all()
        chunks: list[IndexedChunk] = []
        for embedding, document in rows:
            if area:
                parts = document.path.split("/")
                if len(parts) < 3 or parts[1] != area:
                    continue
            if category:
                parts = document.path.split("/")
                if len(parts) < 2 or parts[0] != category:
                    continue
            chunks.append(
                IndexedChunk(
                    path=document.path,
                    content_hash=embedding.content_hash,
                    commit=document.head_commit,
                    chunk_id=embedding.chunk_id,
                    vector=tuple(float(value) for value in embedding.vector),
                )
            )
        return chunks

    def _to_schema(self, row) -> KnowledgeEmbeddingRead:
        return KnowledgeEmbeddingRead(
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
