"""Síntesis basada en las fuentes recuperadas por la investigación guiada.

Find consume su propia cuota de investigación (``find_budget``) sobre
los destinos autorizados y su cuota de síntesis aparte
(``synthesis_budget``). La síntesis recibe exclusivamente las fuentes
recuperadas y el número de invocaciones permitido; nunca el razonamiento.
"""

from dataclasses import dataclass
from uuid import uuid4

from core.config.settings import settings
from core.lib.debug import emit_test_trace, preview, trace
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
from ..search.destinations import resolve_destinations
from ..search.guided import TERMINATION_CLARIFICATION
from ..search.planner import JevResearchPlanner
from ..search.services import KnowledgeSearchService
from .research import KnowledgeFindResearchService


@dataclass(frozen=True)
class KnowledgeFindResult:
    synthesis: SynthesisResult | None
    sources: tuple[SearchHit, ...]
    partial_coverage: bool = False
    retrieval: str = "lexical"
    clarification: str | None = None


@Services(KnowledgeSearchService)
class KnowledgeFindService(Service):
    """Investiga el corpus y sintetiza exclusivamente la evidencia verificada."""

    KnowledgeSearchService: KnowledgeSearchService

    def __init__(
        self,
        search_service=None,
        synthesis_provider=None,
        catalog=None,
        planner=None,
        configuration_service=None,
        research_service=None,
        specialist=None,
    ) -> None:
        super().__init__()
        self._search_service = search_service
        self._synthesis_provider = synthesis_provider
        self._catalog = catalog
        self._planner = planner or JevResearchPlanner()
        self._configuration = configuration_service or AIConfigurationService()
        self._research_service = research_service
        self._specialist = specialist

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
        language_tag = resolve_language(None, query, fallback=language or "en")
        research = self._research_service
        if research is None:
            specialist = self._specialist
            if specialist is None:
                specialist = await self._planner.specialist_provider(db=db)
            research = KnowledgeFindResearchService(
                search=search_service,
                planner=self._planner,
                specialist=specialist,
            )
        result, error = await research.research(
            query,
            destinations,
            rounds=configuration.find_budget,
            retrieval_budget=configuration.search_budget,
            db=db,
            locale=language_tag,
        )
        if error:
            return None, error
        assert result is not None
        clarification = result.clarification
        if result.termination == TERMINATION_CLARIFICATION and clarification:
            return KnowledgeFindResult(
                synthesis=None,
                sources=(),
                partial_coverage=result.partial_coverage,
                retrieval=result.retrieval,
                clarification=clarification,
            ), None
        evidence = result.evidence
        if not evidence:
            return None, None

        sources = tuple(
            Source(
                reference=item.reference,
                path=item.path,
                commit=item.commit,
                excerpt=item.excerpt,
                score=item.score,
            )
            for item in evidence
        )
        synthesis = None
        if configuration.synthesis_budget > 0:
            provider = self._synthesis_provider
            if provider is None:
                provider = await configured_synthesis_provider(db=db)
            trace(
                "find.synthesis.request",
                evidence_count=len(sources),
                references=[source.reference for source in sources],
                language=language_tag,
                synthesis_budget=configuration.synthesis_budget,
                partial_coverage=result.partial_coverage,
            )
            emit_test_trace(
                "synthesis.context",
                instruction=query,
                language=language_tag,
                synthesis_budget=configuration.synthesis_budget,
                partial_coverage=result.partial_coverage,
                sources=[
                    {
                        "reference": source.reference,
                        "path": source.path,
                        "commit": source.commit,
                        "excerpt": source.excerpt,
                        "score": source.score,
                    }
                    for source in sources
                ],
            )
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
            trace(
                "find.synthesis.response",
                citations=list(synthesis.citations),
                text=preview(synthesis.text),
            )
        return KnowledgeFindResult(
            synthesis=synthesis,
            sources=tuple(
                SearchHit(
                    reference=item.reference,
                    path=item.path,
                    commit=item.commit,
                    excerpt=item.excerpt,
                    score=item.score,
                )
                for item in evidence
            ),
            partial_coverage=result.partial_coverage,
            retrieval=result.retrieval,
            clarification=clarification,
        ), None
