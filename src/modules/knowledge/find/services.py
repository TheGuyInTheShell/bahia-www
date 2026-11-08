"""Síntesis basada en las fuentes recuperadas por la investigación guiada.

Find consume su propia cuota de investigación (``find_budget``) sobre
los destinos autorizados y su cuota de síntesis aparte
(``synthesis_budget``). La síntesis recibe exclusivamente las fuentes
recuperadas y el número de invocaciones permitido; nunca el razonamiento.
"""

from dataclasses import dataclass
from uuid import uuid4

from core.config.settings import settings
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ...ai.configuration import AIConfigurationService
from ...ai.providers.contracts import (
    Source,
    SynthesisInput,
    SynthesisResult,
    resolve_language,
)
from ...ai.synthesis.services import configured_synthesis_provider
from ...documents.search.schemas import SearchHit
from ..search.guided import (
    TERMINATION_CLARIFICATION,
    GuidedResearchService,
)
from ..search.destinations import resolve_destinations
from ..search.planner import JevResearchPlanner, resolve_clarification
from ..search.services import KnowledgeSearchService

FIND_SOURCE_LIMIT = 3


@dataclass(frozen=True)
class KnowledgeFindResult:
    synthesis: SynthesisResult | None
    sources: tuple[SearchHit, ...]
    partial_coverage: bool = False
    retrieval: str = "lexical"
    clarification: str | None = None


@Services(KnowledgeSearchService, GuidedResearchService)
class KnowledgeFindService(Service):
    """Investiga las fuentes y sintetiza exclusivamente las tres primeras."""

    KnowledgeSearchService: KnowledgeSearchService
    GuidedResearchService: GuidedResearchService

    def __init__(
        self,
        search_service=None,
        synthesis_provider=None,
        catalog=None,
        planner=None,
        configuration_service=None,
    ) -> None:
        super().__init__()
        self._search_service = search_service
        self._synthesis_provider = synthesis_provider
        self._catalog = catalog
        self._planner = planner or JevResearchPlanner()
        self._configuration = configuration_service or AIConfigurationService()

    async def _destinations(self, area, db, search_service):
        """Resuelve el catálogo autorizado vía el resolver compartido."""
        fallback = getattr(search_service, "destinations", None)
        return await resolve_destinations(
            area=area, db=db, catalog=self._catalog, fallback=fallback
        )

    @handle_service_errors
    async def find(
        self,
        query: str,
        area: str | None = None,
        language: str | None = None,
        db=None,
    ) -> ServiceResult[KnowledgeFindResult | None]:
        query = (query or "").strip()
        if not query:
            return None, None
        configuration, error = await self._configuration.get_openrouter_settings(db=db)
        if error:
            return None, error
        search_service = self._search_service or self.KnowledgeSearchService
        destinations = await self._destinations(area, db, search_service)
        result, error = await self.GuidedResearchService.research(
            "find",
            query,
            destinations,
            configuration.find_budget,
            search=search_service,
            planner=self._planner,
            db=db,
        )
        if error:
            return None, error
        language_tag = resolve_language(language, query)
        clarification = (
            resolve_clarification(result.clarification, language_tag)
            if result.termination == TERMINATION_CLARIFICATION
            else None
        )
        hits = result.hits[:FIND_SOURCE_LIMIT]
        if not hits:
            if clarification:
                return KnowledgeFindResult(
                    synthesis=None,
                    sources=(),
                    partial_coverage=result.partial_coverage,
                    retrieval=result.retrieval,
                    clarification=clarification,
                ), None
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
        synthesis = None
        if configuration.synthesis_budget > 0:
            provider = self._synthesis_provider
            if provider is None:
                provider = await configured_synthesis_provider(db=db)
            synthesis = await provider.generate(
                SynthesisInput(
                    system_prompt=(
                        "Answer only from retrieved Knowledge sources. Cite every claim "
                        "with its exact source reference inside <result> tags. "
                        "Do not invent facts."
                    ),
                    user_prompt=query,
                    context=sources,
                    language=language_tag,
                    token_budget=settings.SYNTHESIS_MAX_TOKENS,
                    operation_id=uuid4().hex,
                )
            )
        return KnowledgeFindResult(
            synthesis=synthesis,
            sources=tuple(hits),
            partial_coverage=result.partial_coverage,
            retrieval=result.retrieval,
            clarification=clarification,
        ), None
