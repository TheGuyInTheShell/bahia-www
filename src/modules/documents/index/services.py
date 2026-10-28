"""Sincronización del índice de embeddings.

El índice es derivado y su actualización es **síncrona**: dentro de la
misma petición que confirma el commit. Si la indexación falla, el
documento permanece committed y el índice queda ``stale``. Reindexar
requiere una petición explícita, y los resultados nunca se anuncian
frescos antes de estar indexados.
"""

import hashlib
from dataclasses import dataclass

from core.config.settings import settings
from core.lib.decorators.services import Services
from ...ai.configuration import AIConfigurationService
from ...ai.embedding.services import configured_embedding_provider
from ...ai.providers.contracts import EmbeddingInput
from ..constants import INDEX_READY, INDEX_STALE
from ..git.services import GitService
from ..search.schemas import DocumentSummary
from .prepared import PreparedDocumentIndex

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


@Services(AIConfigurationService)
class IndexService:
    """Mantiene el índice de embeddings de un documento al día."""

    AIConfigurationService: AIConfigurationService

    def __init__(self, git: GitService, provider=None):
        self._git = git
        self._custom_provider = provider is not None
        self._provider = provider or configured_embedding_provider()

    @property
    def provider(self):
        return self._provider

    async def index_document(self, document: DocumentSummary, content: str) -> IndexOutcome:
        """Vectoriza el contenido de un documento.

        Devuelve un resultado con el estado del índice. Un fallo no lanza:
        el documento ya está confirmado en Git y el índice queda
        desactualizado a propósito.
        """
        prepared = await self.prepare_markdown(document, content)
        return IndexOutcome(
            document_id=document.id,
            status=prepared.status,
            chunks=len(prepared.chunks),
            model_id=prepared.model_id,
            model_version=prepared.model_version,
            reason_codes=list(prepared.reason_codes),
        )

    async def prepare_markdown(
        self, document: DocumentSummary, content: str
    ) -> PreparedDocumentIndex:
        """Calcula los vectores de un Markdown sin persistirlos.

        El resultado no es buscable: solo la publicación posterior al commit
        Git los escribe en el índice. Un fallo del provider devuelve el
        estado ``stale`` en lugar de lanzar.
        """
        from ...ai.errors import AIError

        provider = self._provider
        if not self._custom_provider and settings.OPENROUTER_API_KEY:
            configuration, error = await self.AIConfigurationService.get_openrouter_settings()
            if error or configuration is None:
                return PreparedDocumentIndex(
                    path=document.path,
                    document_id=document.id,
                    content=content,
                    content_hash=document.content_hash,
                    status=INDEX_STALE,
                    reason_codes=(getattr(error, "code", "AI_CONFIGURATION_INVALID"),),
                )
            provider = configured_embedding_provider(configuration)

        chunks = provider.chunk(content, document.content_hash)
        texts = [text for _chunk_id, text in chunks]

        try:
            vectors = await provider.embed(
                EmbeddingInput(
                    texts=tuple(texts),
                    content_hash=document.content_hash,
                    model_version=provider.model_version,
                )
            )
            provider.validate(vectors, len(texts))
        except AIError as exc:
            return PreparedDocumentIndex(
                path=document.path,
                document_id=document.id,
                content=content,
                content_hash=document.content_hash,
                status=INDEX_STALE,
                model_id=provider.model_id,
                model_version=provider.model_version,
                dimensions=provider.dimensions,
                reason_codes=(exc.code,),
            )
        except Exception:  # noqa: BLE001 — el fallo no revierte el commit
            return PreparedDocumentIndex(
                path=document.path,
                document_id=document.id,
                content=content,
                content_hash=document.content_hash,
                status=INDEX_STALE,
                model_id=provider.model_id,
                model_version=provider.model_version,
                dimensions=provider.dimensions,
                reason_codes=("INDEX_FAILED",),
            )

        return PreparedDocumentIndex(
            path=document.path,
            document_id=document.id,
            content=content,
            content_hash=document.content_hash,
            status=INDEX_READY,
            model_id=provider.model_id,
            model_version=provider.model_version,
            dimensions=provider.dimensions,
            chunks=tuple(
                {
                    "chunk_id": vector.chunk_id,
                    "chunk_text_hash": vector.chunk_text_hash,
                    "vector": list(vector.values),
                }
                for vector in vectors
            ),
        )

    def content_hash(self, content: str) -> str:
        """Hash del contenido de un documento."""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
