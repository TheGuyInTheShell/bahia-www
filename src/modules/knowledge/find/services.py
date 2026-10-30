"""Síntesis basada en los primeros resultados del corpus de Knowledge."""

from dataclasses import dataclass
from uuid import uuid4

from core.config.settings import settings
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...ai.providers.contracts import (
    Source,
    SynthesisInput,
    SynthesisResult,
    resolve_language,
)
from ...ai.synthesis.services import configured_synthesis_provider
from ...documents.search.schemas import SearchHit
from ..search.services import KnowledgeSearchService

FIND_SOURCE_LIMIT = 3


@dataclass(frozen=True)
class KnowledgeFindResult:
    synthesis: SynthesisResult
    sources: tuple[SearchHit, ...]


@Services(KnowledgeSearchService)
class KnowledgeFindService(Service):
    """Busca fuentes y sintetiza exclusivamente las tres primeras."""

    KnowledgeSearchService: KnowledgeSearchService

    def __init__(self, search_service=None, synthesis_provider=None) -> None:
        super().__init__()
        self._search_service = search_service
        self._synthesis_provider = synthesis_provider

    @handle_service_errors
    async def find(
        self,
        query: str,
        area: str | None = None,
        language: str | None = None,
        db=None,
    ) -> ServiceResult[KnowledgeFindResult | None]:
        search_service = self._search_service or self.KnowledgeSearchService
        result, error = await search_service.search(
            query, area=area, limit=FIND_SOURCE_LIMIT, db=db
        )
        if error:
            return None, error
        hits = (result.hits if result else [])[:FIND_SOURCE_LIMIT]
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
        provider = self._synthesis_provider
        if provider is None:
            provider = await configured_synthesis_provider(db=db)
        synthesis = await provider.generate(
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
        return KnowledgeFindResult(synthesis=synthesis, sources=tuple(hits)), None
