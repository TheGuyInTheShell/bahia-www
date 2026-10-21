"""Sincronización del índice de embeddings.

El índice es derivado y su actualización es **síncrona**: dentro de la
misma petición que confirma el commit. Si la indexación falla, el
documento permanece committed y el índice queda ``stale``. Reindexar
requiere una petición explícita, y los resultados nunca se anuncian
frescos antes de estar indexados.
"""

import hashlib
from dataclasses import dataclass

from ...ai.embedding.services import LocalEmbeddingProvider
from ...ai.providers.contracts import EmbeddingInput
from ..constants import INDEX_READY, INDEX_STALE
from ..git.services import GitService
from ..search.schemas import DocumentSummary

@dataclass(frozen=True)
class IndexOutcome:
    """Resultado de indexar un documento."""

    document_id: str
    status: str
    chunks: int = 0
    model_id: str = ""
    model_version: str = ""
    reason_codes: list[str] | None = None

    @property
    def fresh(self) -> bool:
        return self.status == INDEX_READY


class IndexService:
    """Mantiene el índice de embeddings de un documento al día."""

    def __init__(self, git: GitService, provider=None):
        self._git = git
        self._provider = provider or LocalEmbeddingProvider()

    @property
    def provider(self):
        return self._provider

    async def index_document(self, document: DocumentSummary, content: str) -> IndexOutcome:
        """Vectoriza el contenido de un documento.

        Devuelve un resultado con el estado del índice. Un fallo no lanza:
        el documento ya está confirmado en Git y el índice queda
        desactualizado a propósito.
        """
        from ...ai.errors import AIError

        chunks = self._provider.chunk(content, document.content_hash)
        texts = [text for _chunk_id, text in chunks]

        try:
            vectors = await self._provider.embed(
                EmbeddingInput(
                    texts=tuple(texts),
                    content_hash=document.content_hash,
                    model_version=self._provider.model_version,
                )
            )
            self._provider.validate(vectors, len(texts))
        except AIError as exc:
            return IndexOutcome(
                document_id=document.id,
                status=INDEX_STALE,
                chunks=0,
                model_id=self._provider.model_id,
                model_version=self._provider.model_version,
                reason_codes=[exc.code],
            )
        except Exception:  # noqa: BLE001 — el fallo no revierte el commit
            return IndexOutcome(
                document_id=document.id,
                status=INDEX_STALE,
                chunks=0,
                model_id=self._provider.model_id,
                model_version=self._provider.model_version,
                reason_codes=["INDEX_FAILED"],
            )

        return IndexOutcome(
            document_id=document.id,
            status=INDEX_READY,
            chunks=len(vectors),
            model_id=self._provider.model_id,
            model_version=self._provider.model_version,
        )

    def content_hash(self, content: str) -> str:
        """Hash del contenido de un documento."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
