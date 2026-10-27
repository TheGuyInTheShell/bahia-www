"""Búsqueda de solo lectura sobre el repositorio canónico global."""

from pathlib import Path
from dataclasses import dataclass
from uuid import uuid4

from core.config.settings import settings
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.register.service import Service

from ...ai.providers.contracts import Source, SynthesisInput, SynthesisResult, resolve_language
from ...ai.synthesis.services import GeminiSynthesisProvider
from ...documents.constants import KNOWLEDGE_CATEGORIES
from ...documents.git.locator import RepositoryLocator
from ...documents.git.services import GitService
from ...documents.search.schemas import SearchHit
from ...documents.search.services import DocumentService


@dataclass(frozen=True)
class KnowledgeFindResult:
    synthesis: SynthesisResult
    sources: tuple[SearchHit, ...]


def select_single_hit(hits: list[SearchHit]) -> tuple[list[SearchHit], bool]:
    """Devuelve un ganador solo si es relevante y se distingue del siguiente."""
    if not hits:
        return [], False
    if hits[0].score < 0.7:
        return hits[:3], True
    if len(hits) > 1 and hits[0].score - hits[1].score < 0.1:
        return hits[:3], True
    return hits[:1], False


class KnowledgeSearchService(Service):
    """Busca en Knowledge global y conserva referencias Git de cada resultado."""

    def __init__(
        self,
        locator: RepositoryLocator | None = None,
        synthesis_provider=None,
    ) -> None:
        super().__init__()
        self._locator = locator or RepositoryLocator()
        self._synthesis_provider = synthesis_provider or GeminiSynthesisProvider()

    @handle_service_errors
    async def search(
        self, query: str, area: str | None = None, limit: int = 10
    ) -> ServiceResult[list[SearchHit]]:
        if not query.strip():
            return [], None
        root = self._locator.resolve(self._locator.knowledge_ref())
        git = GitService(Path(root), repo_id=self._locator.knowledge_ref())
        if not git.is_repository():
            return [], None
        area_slug = (area or "").strip()
        prefixes = (
            tuple(f"{category}/{area_slug}" for category in KNOWLEDGE_CATEGORIES)
            if area_slug
            else None
        )
        hits = DocumentService(git).search_lexical(
            query,
            prefixes=prefixes,
            limit=max(1, min(limit, 50)),
        )
        return hits, None

    @handle_service_errors
    async def find(
        self,
        query: str,
        area: str | None = None,
        limit: int = 10,
        language: str | None = None,
    ) -> ServiceResult[KnowledgeFindResult | None]:
        """Sintetiza una respuesta usando únicamente fuentes recuperadas."""
        hits, error = await self.search(query, area=area, limit=limit)
        if error:
            return None, error
        if not hits:
            return None, None
        sources = tuple(
            Source(
                reference=hit.reference,
                path=hit.path,
                commit=hit.commit,
                excerpt=hit.excerpt,
                score=hit.score,
            )
            for hit in hits
        )
        result = await self._synthesis_provider.generate(
            SynthesisInput(
                system_prompt=(
                    "Answer only from retrieved Knowledge sources. Cite every claim "
                    "with its exact source reference inside <result> tags. Do not invent facts."
                ),
                user_prompt=query,
                context=sources,
                language=resolve_language(language, query),
                token_budget=settings.SYNTHESIS_MAX_TOKENS,
                operation_id=uuid4().hex,
            )
        )
        return KnowledgeFindResult(synthesis=result, sources=tuple(hits)), None
