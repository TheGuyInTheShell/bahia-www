"""Búsqueda de solo lectura sobre el repositorio canónico global.

La recuperación es semántica cuando hay provider configurado e índice
compatible; si no, cae a búsqueda léxica y lo declara explícitamente. Los
resultados de commit (memo y diff) se mezclan con los documentos por score.
"""

import hashlib
import re
from pathlib import Path
from typing import Sequence

from core.config.settings import settings
from core.lib.debug import emit_test_trace
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...ai.configuration import AIConfigurationService
from ...ai.embedding.services import configured_embedding_provider, cosine_similarity
from ...ai.providers.contracts import (
    AuthorizedDestination,
    EmbeddingInput,
)
from ...documents.commit_index.search_repository import CommitIndexSearchRepository
from ...documents.constants import KNOWLEDGE_CATEGORIES, SCOPE_KNOWLEDGE
from ...documents.errors import DocumentNotFoundError, PathNotAllowedError
from ...documents.git.locator import RepositoryLocator
from ...documents.git.services import GitService
from ...documents.search.schemas import (
    KnowledgeGetRequest,
    KnowledgeGetResult,
    KnowledgeSearchResultSet,
    SearchHit,
)
from ...documents.search.services import DocumentService, excerpt_of, stable_reference
from ..exceptions import ValidationFailedError
from ..embedding.repository import KnowledgeEmbeddingRepository
from .destinations import knowledge_destinations, resolve_destinations
from .guided import (
    TERMINATION_CLARIFICATION,
    GuidedResearchService,
)
from .planner import JevResearchPlanner, resolve_clarification

GUIDED_SEARCH_MODES = frozenset({"search", "search:one"})
_REFERENCE = re.compile(r"^(.+\.md)@([0-9a-f]{12})$")
_MAX_GET_ITEMS = 50
_MAX_BLOCK_LINES = 500


def select_single_hit(hits: list[SearchHit]) -> tuple[list[SearchHit], bool]:
    """Devuelve un ganador solo si es relevante y se distingue del siguiente."""
    if not hits:
        return [], False
    if hits[0].score < 0.7:
        return hits[:3], True
    if len(hits) > 1 and hits[0].score - hits[1].score < 0.1:
        return hits[:3], True
    return hits[:1], False


@Repositories(KnowledgeEmbeddingRepository, CommitIndexSearchRepository)
@Services(GuidedResearchService)
class KnowledgeSearchService(Service):
    """Busca en Knowledge global y conserva referencias Git de cada resultado."""

    KnowledgeEmbeddingRepository: KnowledgeEmbeddingRepository
    CommitIndexSearchRepository: CommitIndexSearchRepository
    GuidedResearchService: GuidedResearchService

    def __init__(
        self,
        locator: RepositoryLocator | None = None,
        provider=None,
        configuration_service=None,
        catalog=None,
        planner=None,
    ) -> None:
        super().__init__()
        self._locator = locator or RepositoryLocator()
        self._provider = provider
        self._configuration = configuration_service or AIConfigurationService()
        self._catalog = catalog
        self._planner = planner or JevResearchPlanner()

    async def destinations(self, area: str | None = None, db=None):
        """Destinos autorizados para la investigación guiada.

        Catálogo inyectable para pruebas; en producción se deriva del
        corpus canónico (las carpetas de área con su ``index.md``). La
        resolución del catálogo vive en el módulo de destinations para
        que búsqueda y find compartan una sola vía.
        """
        return await resolve_destinations(
            area=area, db=db, catalog=self._catalog, fallback=self._git_destinations
        )

    def _git_destinations(self, area, db):
        return knowledge_destinations(self._git(), area=area)

    async def _budget_for(self, mode: str, db=None):
        configuration, error = await self._configuration.get_openrouter_settings(db=db)
        if error:
            return None, error
        if mode == "search:one":
            return configuration.search_one_budget, None
        if mode == "search":
            return configuration.search_budget, None
        return None, ValidationFailedError("The search mode is not supported.")

    async def _semantic_provider(self):
        if self._provider is not None:
            return self._provider
        if not settings.OPENROUTER_API_KEY:
            return None
        configuration, error = await self._configuration.get_openrouter_settings()
        if error or configuration is None:
            return None
        return configured_embedding_provider(configuration)

    def _git(self) -> GitService:
        root = self._locator.resolve(self._locator.knowledge_ref())
        return GitService(Path(root), repo_id=self._locator.knowledge_ref())

    @handle_service_errors
    async def guided_search(
        self,
        mode: str,
        query: str,
        area: str | None = None,
        limit: int = 10,
        db=None,
        *,
        locale: str = "",
        allowed_areas: set[tuple[str, str]] | None = None,
    ) -> ServiceResult[KnowledgeSearchResultSet]:
        """Investigación guiada por presupuesto sobre destinos autorizados."""
        normalized = (mode or "search").strip()
        if normalized not in GUIDED_SEARCH_MODES:
            return None, ValidationFailedError("The search mode is not supported.")
        query = (query or "").strip()
        if not query:
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None
        budget, error = await self._budget_for(normalized, db=db)
        if error:
            return None, error
        destinations = await self.destinations(area, db)
        if allowed_areas is not None:
            destinations = [
                destination
                for destination in destinations
                if (destination.category, destination.area) in allowed_areas
            ]
        if not destinations:
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None
        result, error = await self.GuidedResearchService.research(
            normalized,
            query,
            destinations,
            budget,
            search=self,
            planner=self._planner,
            db=db,
        )
        if error:
            return None, error
        assert result is not None
        language = (locale or "").strip() or "en"
        clarification = (
            resolve_clarification(result.clarification, language)
            if result.termination == TERMINATION_CLARIFICATION
            else None
        )
        limit = max(1, min(int(limit or 10), 50))
        return KnowledgeSearchResultSet(
            hits=list(result.hits[:limit]),
            retrieval=result.retrieval,
            partial_coverage=result.partial_coverage,
            termination=result.termination,
            clarification=clarification,
        ), None

    @handle_service_errors
    async def lexical_search(
        self,
        query: str,
        area: str | None = None,
        limit: int = 10,
        db=None,
        *,
        category: str | None = None,
    ) -> ServiceResult[KnowledgeSearchResultSet]:
        """Búsqueda léxica explícita dentro de un destino autorizado."""
        if not query.strip():
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None
        git = self._git()
        if not git.is_repository():
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None
        area_slug = (area or "").strip()
        if category and area_slug:
            prefixes = (f"{category}/{area_slug}",)
        elif area_slug:
            prefixes = tuple(
                f"{knowledge_category}/{area_slug}"
                for knowledge_category in KNOWLEDGE_CATEGORIES
            )
        else:
            prefixes = None
        hits = DocumentService(git).search_lexical(
            query,
            prefixes=prefixes,
            limit=max(1, min(limit, 50)),
        )
        return (
            KnowledgeSearchResultSet(
                hits=self._label(hits, git.repo_id),
                retrieval="lexical",
            ),
            None,
        )

    @handle_service_errors
    async def lexical_sweep(
        self,
        query: str,
        destinations: Sequence[AuthorizedDestination],
        *,
        limit: int = 10,
        db=None,
    ) -> ServiceResult[KnowledgeSearchResultSet]:
        """Barrido léxico de todo el catálogo autorizado en una sola pasada.

        Es el piso determinista de ``$[find]``: no elige destinos ni inventa
        ámbitos, solo recorre las carpetas ``{category}/{area}`` que el
        llamador ya autorizó. Sin términos de contenido o sin repositorio no
        hay error: el conjunto vacío lo declara explícitamente.
        """
        prefixes = tuple(
            dict.fromkeys(
                f"{destination.category}/{destination.area}"
                for destination in destinations
            )
        )
        if not prefixes or not query.strip():
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None
        git = self._git()
        if not git.is_repository():
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None
        hits = DocumentService(git).search_lexical(
            query,
            prefixes=prefixes,
            limit=max(1, min(limit, 50)),
        )
        return (
            KnowledgeSearchResultSet(
                hits=self._label(hits, git.repo_id),
                retrieval="lexical",
            ),
            None,
        )

    def read_content(self, path: str) -> str:
        """Contenido íntegro de una ruta ya autorizada por el backend."""
        return DocumentService(self._git()).read_content(path)

    @handle_service_errors
    async def get(
        self,
        items: Sequence[KnowledgeGetRequest],
        db=None,
        *,
        allowed_areas: set[tuple[str, str]] | None = None,
    ) -> ServiceResult[list[KnowledgeGetResult]]:
        """Lee referencias de documentos emitidas por Knowledge.

        La referencia se valida contra el hash del contenido actual antes de
        servirlo; rutas, registros de commit y documentos modificados no se
        aceptan como referencias de contenido.
        """
        if not items or len(items) > _MAX_GET_ITEMS:
            return None, ValidationFailedError(
                f"Provide between 1 and {_MAX_GET_ITEMS} Knowledge references."
            )

        git = self._git()
        documents = DocumentService(git)
        results: list[KnowledgeGetResult] = []
        for item in items:
            match = _REFERENCE.fullmatch(item.reference)
            if match is None:
                results.append(
                    KnowledgeGetResult(reference=item.reference, status="not_found")
                )
                continue
            path = match.group(1)
            parts = Path(path).parts
            if (
                len(parts) < 3
                or parts[0] not in KNOWLEDGE_CATEGORIES
                or not git.is_allowed_document(path)
                or (
                    allowed_areas is not None
                    and (parts[0], parts[1]) not in allowed_areas
                )
            ):
                results.append(
                    KnowledgeGetResult(reference=item.reference, status="not_found")
                )
                continue
            try:
                content = documents.read_content(path)
            except (DocumentNotFoundError, PathNotAllowedError):
                results.append(
                    KnowledgeGetResult(reference=item.reference, status="not_found")
                )
                continue
            if stable_reference(path, hashlib.sha256(content.encode("utf-8")).hexdigest()) != item.reference:
                results.append(
                    KnowledgeGetResult(reference=item.reference, status="stale")
                )
                continue

            lines = content.splitlines(keepends=True)
            start, end = item.start_line, item.end_line
            if (start is None) != (end is None):
                return None, ValidationFailedError(
                    "start_line and end_line must be provided together."
                )
            if start is not None and end is not None:
                if start < 1 or end < start or end - start + 1 > _MAX_BLOCK_LINES:
                    return None, ValidationFailedError(
                        f"Line ranges must contain 1 to {_MAX_BLOCK_LINES} lines."
                    )
                selected = lines[start - 1 : end]
                results.append(
                    KnowledgeGetResult(
                        reference=item.reference,
                        status="ok" if selected else "not_found",
                        path=path,
                        content="".join(selected),
                        start_line=start,
                        end_line=min(end, len(lines)),
                    )
                )
                continue
            results.append(
                KnowledgeGetResult(
                    reference=item.reference,
                    status="ok",
                    path=path,
                    content=content,
                )
            )
        return results, None

    @handle_service_errors
    async def search(
        self,
        query: str,
        area: str | None = None,
        limit: int = 10,
        db=None,
        *,
        category: str | None = None,
    ) -> ServiceResult[KnowledgeSearchResultSet]:
        if not query.strip():
            self._trace_fusion(query, "lexical", 0, 0, 0, 0)
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None
        git = self._git()
        if not git.is_repository():
            self._trace_fusion(query, "lexical", 0, 0, 0, 0)
            return KnowledgeSearchResultSet(hits=[], retrieval="lexical"), None

        area_slug = (area or "").strip()
        categories = (category,) if category else KNOWLEDGE_CATEGORIES
        prefixes = (
            tuple(f"{slug}/{area_slug}" for slug in categories) if area_slug else None
        )
        lexical = DocumentService(git).search_lexical(
            query,
            prefixes=prefixes,
            limit=max(1, min(limit, 50)),
        )
        lexical_hits = self._label(lexical, git.repo_id)

        provider = await self._semantic_provider()
        if provider is None or db is None:
            self._trace_fusion(
                query, "lexical", len(lexical_hits), 0, 0, len(lexical_hits)
            )
            return KnowledgeSearchResultSet(hits=lexical_hits, retrieval="lexical"), None

        try:
            query_vector = await self._embed_query(provider, query)
            chunks = await self._embeddings().list_ready_chunks(
                model_id=provider.model_id,
                model_version=provider.model_version,
                dimensions=provider.dimensions,
                area=area_slug or None,
                category=category,
                db=db,
            )
            commit_hits = await self._commit_search().search_similar(
                query_vector,
                scope=SCOPE_KNOWLEDGE,
                repo_ref=git.repo_id,
                workspace_id=None,
                model_id=provider.model_id,
                model_version=provider.model_version,
                dimensions=provider.dimensions,
                area=area_slug or None,
                category=category,
                limit=limit,
                db=db,
            )
        except Exception:  # noqa: BLE001 — sin índice compatible se degrada
            self._trace_fusion(
                query, "lexical", len(lexical_hits), 0, 0, len(lexical_hits)
            )
            return KnowledgeSearchResultSet(hits=lexical_hits, retrieval="lexical"), None

        if not chunks and not commit_hits:
            self._trace_fusion(
                query, "lexical", len(lexical_hits), 0, 0, len(lexical_hits)
            )
            return KnowledgeSearchResultSet(hits=lexical_hits, retrieval="lexical"), None

        document_hits = self._document_hits(git, query, query_vector, chunks)
        # La coincidencia léxica nunca se descarta por haber resultados
        # vectoriales: ``_merge`` deduplica por referencia y ordena una sola vez.
        merged = self._merge(lexical_hits + document_hits + commit_hits, limit)
        self._trace_fusion(
            query,
            "semantic",
            len(lexical_hits),
            len(document_hits),
            len(commit_hits),
            len(merged),
        )
        return KnowledgeSearchResultSet(hits=merged, retrieval="semantic"), None

    def _trace_fusion(
        self,
        query: str,
        retrieval: str,
        lexical: int,
        semantic: int,
        commits: int,
        merged: int,
    ) -> None:
        """Registra en la traza cuántos resultados aportó cada vía."""
        emit_test_trace(
            "knowledge.search.fusion",
            query=query,
            retrieval=retrieval,
            lexical=lexical,
            semantic=semantic,
            commits=commits,
            merged=merged,
        )

    async def _embed_query(self, provider, query: str) -> tuple[float, ...]:
        digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
        vectors = await provider.embed(
            EmbeddingInput(
                texts=(query,),
                content_hash=digest,
                model_version=provider.model_version,
            )
        )
        return tuple(float(value) for value in vectors[0].values)

    def _document_hits(self, git, query, query_vector, chunks) -> list[SearchHit]:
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
                except Exception:  # noqa: BLE001 — documento ausente en el árbol actual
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
                scope=SCOPE_KNOWLEDGE,
                repo_ref=git.repo_id,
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

    def _label(self, hits: list[SearchHit], repo_ref: str) -> list[SearchHit]:
        return [
            SearchHit(
                reference=hit.reference,
                path=hit.path,
                commit=hit.commit,
                excerpt=hit.excerpt,
                score=hit.score,
                document_id=hit.document_id,
                chunk_id=hit.chunk_id,
                source_kind="document",
                scope=SCOPE_KNOWLEDGE,
                repo_ref=repo_ref,
                index_status="ready",
            )
            for hit in hits
        ]

    def _embeddings(self) -> KnowledgeEmbeddingRepository:
        repository = getattr(self, "KnowledgeEmbeddingRepository", None)
        if repository is not None:
            return repository
        from core.lib.register.container import resolve

        return resolve(KnowledgeEmbeddingRepository)

    def _commit_search(self) -> CommitIndexSearchRepository:
        repository = getattr(self, "CommitIndexSearchRepository", None)
        if repository is not None:
            return repository
        from core.lib.register.container import resolve

        return resolve(CommitIndexSearchRepository)
