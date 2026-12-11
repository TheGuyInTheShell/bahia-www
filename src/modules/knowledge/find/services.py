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
from ...documents.search.schemas import (
    KnowledgeGetRequest,
    KnowledgeGetResult,
    SearchHit,
)
from ..search.destinations import resolve_destinations
from ..search.guided import TERMINATION_CLARIFICATION
from ..search.planner import JevResearchPlanner
from ..search.services import KnowledgeSearchService
from .research import KnowledgeFindResearchService


@dataclass(frozen=True)
class KnowledgeFindResult:
    synthesis: SynthesisResult | None
    sources: tuple[SearchHit, ...]
    documents: tuple[KnowledgeGetResult, ...] = ()
    output_format: str = "synthesis"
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
        output_format: str = "synthesis",
        allowed_areas: set[tuple[str, str]] | None = None,
    ) -> ServiceResult[KnowledgeFindResult | None]:
        query = (query or "").strip()
        if not query:
            return None, None
        configuration, error = await self._configuration.get_openrouter_settings(db=db)
        if error:
            return None, error
        search_service = self._search_service or self.KnowledgeSearchService
        destinations = await self._destinations(area, db, search_service)
        if allowed_areas is not None:
            destinations = [
                destination
                for destination in destinations
                if (destination.category, destination.area) in allowed_areas
            ]
        if not destinations:
            return None, None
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
                output_format=output_format,
                partial_coverage=result.partial_coverage,
                retrieval=result.retrieval,
                clarification=clarification,
            ), None
        evidence = result.evidence
        if not evidence:
            return None, None

        presentation, error = await self.present(
            query,
            tuple(
                SearchHit(
                    reference=item.reference,
                    path=item.path,
                    commit=item.commit,
                    excerpt=item.excerpt,
                    score=item.score,
                )
                for item in evidence
            ),
            output_format=output_format,
            language=language_tag,
            partial_coverage=result.partial_coverage,
            db=db,
            synthesis_budget=configuration.synthesis_budget,
            allowed_areas=allowed_areas,
        )
        if error:
            return None, error
        assert presentation is not None
        return KnowledgeFindResult(
            synthesis=presentation[0],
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
            documents=tuple(presentation[1]),
            output_format=output_format,
            partial_coverage=result.partial_coverage,
            retrieval=result.retrieval,
            clarification=clarification,
        ), None

    @handle_service_errors
    async def present(
        self,
        query: str,
        hits: tuple[SearchHit, ...] | list[SearchHit],
        *,
        output_format: str,
        language: str = "en",
        partial_coverage: bool = False,
        db=None,
        synthesis_budget: int | None = None,
        allowed_areas: set[tuple[str, str]] | None = None,
    ) -> ServiceResult[tuple[SynthesisResult | None, list[KnowledgeGetResult]]]:
        """Aplica el formato pedido a evidencia ya recuperada."""
        language = resolve_language(None, query, fallback=language or "en")
        supported = {"references", "raw", "summary", "synthesis", "mixed"}
        if output_format not in supported:
            from ..exceptions import ValidationFailedError

            return None, ValidationFailedError(
                "The Knowledge response format is not supported."
            )

        documents: list[KnowledgeGetResult] = []
        if output_format in {"raw", "mixed"} and hits:
            search_service = self._search_service or self.KnowledgeSearchService
            get_kwargs = {"db": db}
            if allowed_areas is not None:
                get_kwargs["allowed_areas"] = allowed_areas
            loaded_documents, error = await search_service.get(
                [KnowledgeGetRequest(reference=hit.reference) for hit in hits],
                **get_kwargs,
            )
            if error:
                return None, error
            assert loaded_documents is not None
            documents = loaded_documents

        synthesis = None
        if output_format in {"summary", "synthesis", "mixed"} and hits:
            if synthesis_budget is None:
                configuration, error = await self._configuration.get_openrouter_settings(db=db)
                if error:
                    return None, error
                synthesis_budget = configuration.synthesis_budget
            if synthesis_budget > 0:
                sources = tuple(
                    Source(
                        reference=item.reference,
                        path=item.path,
                        commit=item.commit,
                        excerpt=item.excerpt,
                        score=item.score,
                    )
                    for item in hits
                )
                provider = self._synthesis_provider
                if provider is None:
                    provider = await configured_synthesis_provider(db=db)
                trace(
                    "find.synthesis.request",
                    evidence_count=len(hits),
                    references=[hit.reference for hit in hits],
                    language=language,
                    synthesis_budget=synthesis_budget,
                    partial_coverage=partial_coverage,
                    output_format=output_format,
                )
                emit_test_trace(
                    "synthesis.context",
                    instruction=query,
                    language=language,
                    synthesis_budget=synthesis_budget,
                    partial_coverage=partial_coverage,
                    sources=[
                        {
                            "reference": hit.reference,
                            "path": hit.path,
                            "commit": hit.commit,
                            "excerpt": hit.excerpt,
                            "score": hit.score,
                        }
                        for hit in hits
                    ],
                )
                prompt = (
                    "Summarize the retrieved Knowledge sources. Cite each key point "
                    "with its exact source reference inside <result> tags. Do not "
                    "invent facts."
                    if output_format == "summary"
                    else "Answer the user's instruction using only retrieved Knowledge "
                    "sources. Cite every claim with its exact source reference inside "
                    "<result> tags. Do not invent facts."
                )
                synthesis = await provider.generate(
                    SynthesisInput(
                        system_prompt=prompt,
                        user_prompt=query,
                        context=sources,
                        language=language,
                        token_budget=settings.SYNTHESIS_MAX_TOKENS,
                        operation_id=uuid4().hex,
                    )
                )
                trace(
                    "find.synthesis.response",
                    citations=list(synthesis.citations),
                    text=preview(synthesis.text),
                )
        return (synthesis, documents), None
