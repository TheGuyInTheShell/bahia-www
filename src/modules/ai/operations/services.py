"""Consulta operativa explícita: catálogo autorizado, selección y búsqueda.

El backend construye el catálogo después de autorizar al usuario y aplica
los límites. El selector solo puede devolver IDs presentes en ese catálogo;
una selección vacía, desconocida o de baja confianza pide aclaración y no
ejecuta ninguna búsqueda. La operación es single-pass: no hay recuperación
iterativa ni feedback al selector.
"""

import re
from typing import Sequence

from core.config.settings import settings
from core.lib.debug import emit_test_trace
from core.lib.decorators.exceptions import ServiceResult
from core.lib.register.service import Service

from ..providers.contracts import (
    AuthorizedDestination,
    DestinationSelection,
    DestinationSelectionInput,
    Source,
    SynthesisInput,
    resolve_language,
)
from ..synthesis.services import GeminiSynthesisProvider
from .schemas import QueryOperationResult

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


class JevDestinationSelector:
    """Selector de destinos sobre un catálogo ya autorizado.

    Sin proveedor LLM configurado usa afinidad léxica determinista: nunca
    inventa IDs, nunca sale del catálogo y pide aclaración si no hay una
    coincidencia clara.
    """

    def __init__(self, threshold: float | None = None) -> None:
        self._threshold = (
            threshold if threshold is not None else settings.CLASSIFIER_MIN_CONFIDENCE
        )

    async def select_destinations(
        self, input: DestinationSelectionInput
    ) -> DestinationSelection:
        destinations = input.destinations
        if not destinations:
            return DestinationSelection((), 0.0, self._clarify(input.locale))
        if len(destinations) == 1:
            return DestinationSelection((destinations[0].id,), 1.0, None)

        terms = {word.lower() for word in _WORD.findall(input.instruction)}
        if not terms:
            return DestinationSelection((), 0.0, self._clarify(input.locale))

        scored: list[tuple[float, AuthorizedDestination]] = []
        for destination in destinations:
            haystack = " ".join(
                (
                    destination.category,
                    destination.area,
                    destination.description,
                )
            ).lower()
            words = {word for word in _WORD.findall(haystack)}
            overlap = len(terms & words)
            score = overlap / max(1, len(terms))
            scored.append((score, destination))
        scored.sort(key=lambda item: (-item[0], item[1].id))
        best_score = scored[0][0]
        if best_score < self._threshold:
            return DestinationSelection((), best_score, self._clarify(input.locale))

        cap = max(1, settings.MAX_QUERY_DESTINATIONS)
        selected = [
            destination.id
            for score, destination in scored
            if score >= max(self._threshold, best_score * 0.8)
        ][:cap]
        return DestinationSelection(tuple(selected), best_score, None)

    @staticmethod
    def _clarify(locale: str) -> str:
        if locale.startswith("es"):
            return "¿Sobre qué área de conocimiento quieres consultar?"
        return "Which knowledge area would you like to query?"


class QueryOperationService(Service):
    """Ejecuta una consulta explícita en una sola pasada."""

    def __init__(
        self,
        selector=None,
        knowledge_search=None,
        workspace_search=None,
        synthesis=None,
        catalog=None,
    ) -> None:
        super().__init__()
        self._selector = selector or JevDestinationSelector()
        self._knowledge_search = knowledge_search
        self._workspace_search = workspace_search
        self._synthesis = synthesis
        self._catalog_provider = catalog

    async def execute(
        self,
        user_id: int,
        instruction: str,
        workspace_id: int | None = None,
        operation_id: str = "",
        locale: str = "",
        db=None,
    ) -> ServiceResult[QueryOperationResult]:
        if not instruction.strip():
            clarification = self._clarify(locale)
            emit_test_trace(
                "query.destination_selection",
                instruction=instruction,
                status="needs_clarification",
                catalog_ids=[],
                target_ids=[],
                selected_destination_ids=[],
                rejected_destination_ids=[],
                confidence=0.0,
                clarification=clarification,
            )
            return QueryOperationResult(
                status="needs_clarification",
                clarification=clarification,
            ), None

        catalog, error = await (
            self._catalog_provider(user_id, workspace_id, db)
            if self._catalog_provider is not None
            else self._catalog(user_id, workspace_id, db)
        )
        if error:
            return None, error
        if not catalog:
            clarification = self._clarify(locale)
            emit_test_trace(
                "query.destination_selection",
                instruction=instruction,
                status="needs_clarification",
                catalog_ids=[],
                target_ids=[],
                selected_destination_ids=[],
                rejected_destination_ids=[],
                confidence=0.0,
                clarification=clarification,
            )
            return QueryOperationResult(
                status="needs_clarification",
                clarification=clarification,
            ), None

        selection = await self._selector.select_destinations(
            DestinationSelectionInput(
                instruction=instruction,
                destinations=tuple(catalog),
                locale=locale,
                operation_id=operation_id,
            )
        )
        allowed = {destination.id: destination for destination in catalog}
        selected_ids = list(dict.fromkeys(selection.target_ids))
        selected = [
            allowed[target_id] for target_id in selected_ids if target_id in allowed
        ]
        cap = max(1, settings.MAX_QUERY_DESTINATIONS)
        selected = selected[:cap]
        rejected_ids = [
            target_id for target_id in selected_ids if target_id not in allowed
        ]
        needs_clarification = (
            not selected
            or selection.confidence < settings.CLASSIFIER_MIN_CONFIDENCE
        )
        emit_test_trace(
            "query.destination_selection",
            instruction=instruction,
            status=(
                "needs_clarification" if needs_clarification else "selected"
            ),
            catalog_ids=[destination.id for destination in catalog],
            target_ids=selected_ids,
            selected_destination_ids=[
                destination.id
                for destination in ([] if needs_clarification else selected)
            ],
            rejected_destination_ids=rejected_ids,
            confidence=selection.confidence,
            clarification=selection.clarification,
        )

        if needs_clarification:
            return QueryOperationResult(
                status="needs_clarification",
                clarification=selection.clarification or self._clarify(locale),
            ), None

        hits = []
        for destination in selected:
            emit_test_trace(
                "retrieval.search.start",
                scope="workspace" if destination.workspace_id is not None else "knowledge",
                destination_id=destination.id,
                category=destination.category,
                area=destination.area,
                query=instruction,
            )
            destination_hits, search_error = await self._search(
                destination, instruction, user_id, workspace_id, db
            )
            if search_error:
                emit_test_trace(
                    "retrieval.search.failed",
                    destination_id=destination.id,
                    query=instruction,
                    error_code=getattr(search_error, "code", ""),
                )
                return None, search_error
            hit_list = list(getattr(destination_hits, "hits", destination_hits) or [])
            emit_test_trace(
                "retrieval.search.result",
                destination_id=destination.id,
                category=destination.category,
                area=destination.area,
                query=instruction,
                retrieval=getattr(destination_hits, "retrieval", ""),
                hit_count=len(hit_list),
                references=[hit.reference for hit in hit_list],
                excerpts=[hit.excerpt for hit in hit_list],
            )
            hits.extend(hit_list)

        limit = max(1, settings.MAX_QUERY_RESULTS)
        hits.sort(key=lambda hit: (-hit.score, hit.path))
        hits = hits[:limit]

        answer, citations = await self._synthesize(
            instruction, hits, locale, operation_id
        )
        emit_test_trace(
            "query.completed",
            status="completed",
            answer=answer,
            citations=list(citations),
            hit_count=len(hits),
            destination_ids=[destination.id for destination in selected],
            references=[hit.reference for hit in hits],
        )
        return QueryOperationResult(
            status="completed",
            answer=answer,
            citations=tuple(citations),
            destinations=tuple(selected),
            hits=tuple(hits),
        ), None

    async def _search(
        self, destination, instruction, user_id, workspace_id, db
    ):
        if destination.workspace_id is None:
            service = self._knowledge_search_service()
            return await service.search(
                instruction, area=destination.area, limit=settings.MAX_QUERY_RESULTS, db=db
            )
        service = self._workspace_search_service()
        return await service.search(
            workspace_id=destination.workspace_id,
            user_id=user_id,
            query=instruction,
            area=destination.area,
            limit=settings.MAX_QUERY_RESULTS,
            db=db,
        )

    async def _synthesize(self, instruction, hits, locale, operation_id):
        if not hits:
            return None, ()
        provider = self._synthesis or GeminiSynthesisProvider()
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
        language = resolve_language(locale, instruction)
        emit_test_trace(
            "synthesis.context",
            instruction=instruction,
            language=language,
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
        try:
            result = await provider.generate(
                SynthesisInput(
                    system_prompt=(
                        "Answer only from the retrieved sources. Cite every claim "
                        "with its exact source reference inside <result> tags. "
                        "Do not invent facts or destinations."
                    ),
                    user_prompt=instruction,
                    context=sources,
                    language=language,
                    token_budget=settings.SYNTHESIS_MAX_TOKENS,
                    operation_id=operation_id,
                )
            )
        except Exception:  # noqa: BLE001 — sin síntesis se devuelven las fuentes
            return None, ()
        return result.text, result.citations

    async def _catalog(self, user_id: int, workspace_id: int | None, db):
        from ...documents.constants import KNOWLEDGE_CATEGORIES, WORKSPACE_CATEGORIES

        if workspace_id is None:
            from ...knowledge.area.services import KnowledgeAreaService

            service = self._knowledge_area_service()
            areas, error = await service.list_areas(db=db)
            if error:
                return [], error
            slugs = sorted({area.slug for area in areas}) or ["shared"]
            return [
                AuthorizedDestination(
                    id=f"knowledge:{category}:{slug}",
                    scope="knowledge",
                    repo_ref=settings.KNOWLEDGE_REPO_REF,
                    workspace_id=None,
                    category=category,
                    area=slug,
                    description=next(
                        (
                            area.description
                            for area in areas
                            if area.slug == slug and area.category == category
                        ),
                        "",
                    ),
                )
                for category in KNOWLEDGE_CATEGORIES
                for slug in slugs
            ], None

        from ...workspaces.authorization.services import AuthorizationService
        from ...workspaces.search.workspace_lookup import resolve_repo_ref

        _, error = await self._authorization().resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return [], error
        repo_ref, error = await resolve_repo_ref(workspace_id)
        if error:
            return [], error
        areas = await self._workspace_areas(workspace_id, db)
        return [
            AuthorizedDestination(
                id=f"workspace:{category}:{slug}",
                scope="workspace",
                repo_ref=repo_ref,
                workspace_id=workspace_id,
                category=category,
                area=slug,
            )
            for category in WORKSPACE_CATEGORIES
            for slug in areas
        ], None

    async def _workspace_areas(self, workspace_id: int, db) -> list[str]:
        from ...workspaces.document.repository import DocumentRepository

        try:
            documents = await DocumentRepository().list_documents(workspace_id, db=db)
        except Exception:  # noqa: BLE001 — sin documentos solo existe shared
            return ["shared"]
        areas = {
            path.split("/")[1]
            for path in (document.path for document in documents)
            if len(path.split("/")) > 2
        }
        return sorted(areas) or ["shared"]

    def _knowledge_search_service(self):
        if self._knowledge_search is None:
            from ...knowledge.search.services import KnowledgeSearchService

            self._knowledge_search = KnowledgeSearchService()
        return self._knowledge_search

    def _workspace_search_service(self):
        if self._workspace_search is None:
            from ...workspaces.search.services import SearchService

            self._workspace_search = SearchService()
        return self._workspace_search

    def _knowledge_area_service(self):
        from ...knowledge.area.services import KnowledgeAreaService

        return KnowledgeAreaService()

    def _authorization(self):
        from ...workspaces.authorization.services import AuthorizationService

        return AuthorizationService()

    @staticmethod
    def _clarify(locale: str) -> str:
        return JevDestinationSelector._clarify(locale)

