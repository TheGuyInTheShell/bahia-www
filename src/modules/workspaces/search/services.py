"""Búsqueda en el alcance autorizado.

La búsqueda nunca amplía el alcance: solo se recuperan documentos que el
usuario puede ver. Cada fragmento lleva su procedencia —ruta, commit y
referencia estable— para que el origen sea reconstruible.

La recuperación es semántica cuando hay provider configurado e índice
compatible; si no, cae a búsqueda léxica y lo declara.
"""

import hashlib
from pathlib import Path
from typing import Protocol, Sequence

from core.config.settings import settings
from core.lib.decorators.exceptions import ServiceResult
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...ai.configuration import AIConfigurationService
from ...ai.embedding.services import configured_embedding_provider, cosine_similarity
from ...ai.providers.contracts import EmbeddingInput
from ...documents.commit_index.search_repository import CommitIndexSearchRepository
from ...documents.constants import SCOPE_WORKSPACE, WORKSPACE_CATEGORIES
from ...documents.git.locator import RepositoryLocator
from ...documents.git.services import GitService
from ...documents.search.schemas import KnowledgeSearchResultSet, SearchHit
from ...documents.search.services import excerpt_of, stable_reference
from ..authorization.services import AuthorizationService
from ..embedding.repository import EmbeddingRepository
from .corpus import WorkspaceCorpusSearcher


class CorpusSearcher(Protocol):
    """Contrato del buscador léxico sobre el corpus canónico."""

    def search(
        self,
        repo_ref: str,
        query: str,
        prefixes: Sequence[str] | None = None,
        limit: int = 10,
    ) -> list[SearchHit]: ...


@Repositories(EmbeddingRepository, CommitIndexSearchRepository)
@Services(AuthorizationService)
class SearchService(Service):
    """Recupera fragmentos del workspace con su fuente."""

    EmbeddingRepository: EmbeddingRepository
    CommitIndexSearchRepository: CommitIndexSearchRepository
    AuthorizationService: AuthorizationService

    def __init__(
        self,
        provider=None,
        locator: RepositoryLocator | None = None,
        configuration_service=None,
    ) -> None:
        super().__init__()
        self._provider = provider
        self._locator = locator or RepositoryLocator()
        self._configuration = configuration_service or AIConfigurationService()
        self._searcher: CorpusSearcher | None = None

    def set_searcher(self, searcher: CorpusSearcher) -> None:
        """Permite sustituir el buscador léxico por uno ya configurado."""
        self._searcher = searcher

    @property
    def searcher(self) -> CorpusSearcher | None:
        return self._searcher

    async def _semantic_provider(self):
        if self._provider is not None:
            return self._provider
        if not settings.OPENROUTER_API_KEY:
            return None
        configuration, error = await self._configuration.get_openrouter_settings()
        if error or configuration is None:
            return None
        return configured_embedding_provider(configuration)

    @injectable
    async def search(
        self,
        workspace_id: int,
        user_id: int,
        query: str,
        area: str | None = None,
        limit: int = 10,
        db=None,
    ) -> ServiceResult[KnowledgeSearchResultSet]:
        """Busca fragmentos visibles para el usuario."""
        from .workspace_lookup import resolve_repo_ref

        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        if not query.strip():
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None

        repo_ref, error = await resolve_repo_ref(workspace_id)
        if error:
            return None, error

        area_slug = (area or "").strip()
        prefixes = (
            tuple(f"{category}/{area_slug}" for category in WORKSPACE_CATEGORIES)
            if area_slug
            else None
        )
        searcher = self._searcher or WorkspaceCorpusSearcher(self._locator)
        lexical = [
            SearchHit(
                reference=hit.reference,
                path=hit.path,
                commit=hit.commit,
                excerpt=hit.excerpt,
                score=hit.score,
                document_id=hit.document_id,
                chunk_id=hit.chunk_id,
                source_kind="document",
                scope=SCOPE_WORKSPACE,
                workspace_id=workspace_id,
                repo_ref=repo_ref,
            )
            for hit in searcher.search(
                repo_ref, query, prefixes=prefixes, limit=max(1, min(limit, 50))
            )
        ]

        provider = await self._semantic_provider()
        if provider is None or db is None:
            return KnowledgeSearchResultSet(hits=lexical, retrieval="lexical"), None

        try:
            digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
            vectors = await provider.embed(
                EmbeddingInput(
                    texts=(query,),
                    content_hash=digest,
                    model_version=provider.model_version,
                )
            )
            query_vector = tuple(float(value) for value in vectors[0].values)
            chunks = await self.EmbeddingRepository.list_ready_chunks(
                workspace_id=workspace_id,
                model_id=provider.model_id,
                model_version=provider.model_version,
                dimensions=provider.dimensions,
                area=area_slug or None,
                db=db,
            )
            commit_hits = await self.CommitIndexSearchRepository.search_similar(
                query_vector,
                scope=SCOPE_WORKSPACE,
                repo_ref=repo_ref,
                workspace_id=workspace_id,
                model_id=provider.model_id,
                model_version=provider.model_version,
                dimensions=provider.dimensions,
                area=area_slug or None,
                limit=limit,
                db=db,
            )
        except Exception:  # noqa: BLE001 — sin índice compatible se degrada
            return KnowledgeSearchResultSet(hits=lexical, retrieval="lexical"), None

        if not chunks and not commit_hits:
            return KnowledgeSearchResultSet(hits=lexical, retrieval="lexical"), None

        git = GitService(
            Path(self._locator.resolve(repo_ref)), repo_id=repo_ref
        )
        document_hits = self._document_hits(
            git, workspace_id, repo_ref, query, query_vector, chunks
        )
        merged = self._merge(document_hits + commit_hits, limit)
        return KnowledgeSearchResultSet(hits=merged, retrieval="semantic"), None

    def _document_hits(
        self, git, workspace_id, repo_ref, query, query_vector, chunks
    ) -> list[SearchHit]:
        best: dict[str, SearchHit] = {}
        excerpts: dict[str, str] = {}
        for chunk in chunks:
            score = cosine_similarity(tuple(query_vector), tuple(chunk.vector))
            current = best.get(chunk.path)
            if current is not None and score <= current.score:
                continue
            if chunk.path not in excerpts:
                try:
                    excerpts[chunk.path] = excerpt_of(git.read(chunk.path), query)
                except Exception:  # noqa: BLE001 — documento ausente en el árbol
                    excerpts[chunk.path] = ""
            best[chunk.path] = SearchHit(
                reference=stable_reference(chunk.path, chunk.content_hash),
                path=chunk.path,
                commit=chunk.commit,
                excerpt=excerpts[chunk.path],
                score=score,
                document_id=stable_reference(chunk.path, chunk.content_hash),
                chunk_id=chunk.chunk_id,
                source_kind="document",
                scope=SCOPE_WORKSPACE,
                workspace_id=workspace_id,
                repo_ref=repo_ref,
                commit_sha=chunk.commit,
                index_status=chunk.index_status,
            )
        return list(best.values())

    def _merge(self, hits: list[SearchHit], limit: int) -> list[SearchHit]:
        by_reference: dict[str, SearchHit] = {}
        for hit in hits:
            current = by_reference.get(hit.reference)
            if current is None or hit.score > current.score:
                by_reference[hit.reference] = hit
        merged = sorted(by_reference.values(), key=lambda hit: (-hit.score, hit.path))
        return merged[:limit]
