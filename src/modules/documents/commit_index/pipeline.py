"""Publicación del índice Markdown después del commit Git.

Preparar y publicar son pasos distintos: la preparación calcula vectores sin
escribirlos y la publicación —solo tras confirmar Git— registra la
referencia y activa los vectores. Si la publicación falla, el documento
queda ``stale`` y el commit se conserva.
"""

from typing import Sequence

from ..constants import INDEX_READY, INDEX_STALE
from ..index.prepared import MarkdownSource, PreparedDocumentIndex
from ..index.services import IndexService
from .services import CommitIndexOutcome


def _chunks(prepared: PreparedDocumentIndex) -> list[dict]:
    return [
        {
            "chunk_id": chunk["chunk_id"],
            "chunk_text_hash": chunk["chunk_text_hash"],
            "vector": list(chunk["vector"]),
        }
        for chunk in prepared.chunks
    ]


class KnowledgeMarkdownIndexer:
    """Publica el índice Markdown del corpus global."""

    def __init__(self, index_service: IndexService, documents, embeddings, area_for_path=None):
        self._index = index_service
        self._documents = documents
        self._embeddings = embeddings
        self._area_for_path = area_for_path

    async def prepare(
        self, sources: Sequence[MarkdownSource]
    ) -> list[PreparedDocumentIndex]:
        return [
            await self._index.prepare_markdown(source.document, source.content)
            for source in sources
        ]

    async def persist(
        self,
        prepared: Sequence[PreparedDocumentIndex],
        *,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        commit_sha: str,
        db,
    ) -> str:
        status = INDEX_READY
        for item in prepared:
            area_id = (
                await self._area_for_path(item.path, db)
                if self._area_for_path is not None
                else None
            )
            document, error = await self._documents.record_commit(
                path=item.path,
                area_id=area_id,
                git_repo_id=repo_ref,
                head_commit=commit_sha,
                content_hash=item.content_hash,
                db=db,
            )
            if error or document is None or not item.ready:
                status = INDEX_STALE
                continue
            _, error = await self._embeddings.index_document(
                document_ref_id=document.id,
                content_hash=item.content_hash,
                chunks=_chunks(item),
                model_id=item.model_id,
                model_version=item.model_version,
                dimensions=item.dimensions,
                db=db,
            )
            if error:
                status = INDEX_STALE
        return status


class WorkspaceMarkdownIndexer:
    """Publica el índice Markdown de un Workspace."""

    def __init__(self, index_service: IndexService, documents, embeddings):
        self._index = index_service
        self._documents = documents
        self._embeddings = embeddings

    async def prepare(
        self, sources: Sequence[MarkdownSource]
    ) -> list[PreparedDocumentIndex]:
        return [
            await self._index.prepare_markdown(source.document, source.content)
            for source in sources
        ]

    async def persist(
        self,
        prepared: Sequence[PreparedDocumentIndex],
        *,
        scope: str,
        repo_ref: str,
        workspace_id: int | None,
        commit_sha: str,
        db,
    ) -> str:
        status = INDEX_READY
        for item in prepared:
            document, error = await self._documents.record_commit(
                workspace_id=workspace_id or 0,
                path=item.path,
                git_repo_id=repo_ref,
                head_commit=commit_sha,
                content_hash=item.content_hash,
                db=db,
            )
            if error or document is None or not item.ready:
                status = INDEX_STALE
                continue
            _, error = await self._embeddings.index_document(
                document_ref_id=document.id,
                content_hash=item.content_hash,
                chunks=_chunks(item),
                model_id=item.model_id,
                model_version=item.model_version,
                dimensions=item.dimensions,
                db=db,
            )
            if error:
                status = INDEX_STALE
        return status


class NullMarkdownIndexer:
    """Sin capa de persistencia no hay publicación de índice."""

    async def prepare(
        self, sources: Sequence[MarkdownSource]
    ) -> list[PreparedDocumentIndex]:
        return [
            PreparedDocumentIndex(
                path=source.document.path,
                document_id=source.document.id,
                content=source.content,
                content_hash=source.document.content_hash,
                status=INDEX_STALE,
                reason_codes=("INDEX_NOT_PUBLISHED",),
            )
            for source in sources
        ]

    async def persist(self, prepared, **kwargs) -> str:
        return INDEX_STALE


class NullCommitIndexer:
    """Sin capa de persistencia no se indexan memo ni diff."""

    async def index_commit(self, bundle, **kwargs) -> CommitIndexOutcome:
        return CommitIndexOutcome(
            status=INDEX_STALE,
            artifacts=(),
            reason_codes=("INDEX_NOT_PUBLISHED",),
        )
