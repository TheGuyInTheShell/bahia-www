"""Coordinador reutilizable de investigación guiada.

El coordinador aplica el presupuesto por modo, conserva una memoria
efímera y un conjunto de firmas de acción válidos solo durante la
operación, y detiene la investigación cuando una acción se repite o se
agota la cuota. La última búsqueda permitida consume cuota y cierra el
ciclo: no hay recuperación ni feedback posterior al planner.

El backend conserva la autoridad sobre los destinos autorizados y los
límites; el planner solo propone acciones sobre ese catálogo cerrado.
"""

import asyncio
import re
import unicodedata
from dataclasses import dataclass
from typing import Protocol, Sequence

from core.config.settings import settings
from core.lib.debug import emit_test_trace
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.register.service import Service

from ...ai.providers.contracts import (
    RESEARCH_TOOL_LEXICAL_SEARCH,
    RESEARCH_TOOL_READ,
    RESEARCH_TOOL_SEARCH,
    AuthorizedDestination,
    ResearchToolAction,
)
from ...documents.search.schemas import SearchHit
from ..exceptions import ValidationFailedError

TERMINATION_COMPLETED = "completed"
TERMINATION_BUDGET_EXHAUSTED = "budget_exhausted"
TERMINATION_REPEATED_ACTION = "repeated_action"
TERMINATION_CLARIFICATION = "clarification"
TERMINATION_NO_PROGRESS = "no_progress"

DEFAULT_CLARIFICATION = "Which knowledge area would you like to research?"

MAX_PROPOSALS_PER_ROUND: int = 3

_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize_action_text(text: str) -> str:
    """Normaliza texto para firmas estables: caso, acentos, puntuación y espacios."""
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.casefold()
    normalized = "".join(
        char
        for char in unicodedata.normalize("NFD", normalized)
        if unicodedata.category(char) != "Mn"
    )
    normalized = _NON_WORD.sub(" ", normalized)
    return _SPACES.sub(" ", normalized).strip()


def action_signature(destination_id: str, query: str) -> str:
    """Firma estable de una acción de búsqueda."""
    return f"{normalize_action_text(destination_id)}|{normalize_action_text(query)}"


def validate_research_tool_action(
    action: ResearchToolAction,
    *,
    destinations: Sequence[AuthorizedDestination],
    references: Sequence[str],
) -> tuple[bool, str]:
    """Valida una herramienta propuesta sin ejecutarla.

    El jurado puede aprobar o rechazar, pero la autoridad final es este
    chequeo determinista: tipo de herramienta, destino del catálogo,
    consulta no vacía y referencia previamente recuperada.
    """
    if not isinstance(action, ResearchToolAction):
        return False, "invalid_action"

    tool = (action.tool or "").strip()
    if tool in (RESEARCH_TOOL_SEARCH, RESEARCH_TOOL_LEXICAL_SEARCH):
        if not (action.destination_id or "").strip():
            return False, "destination_required"
        allowed = {destination.id for destination in destinations}
        if action.destination_id not in allowed:
            return False, "destination_not_authorized"
        if not (action.query or "").strip():
            return False, "query_required"
        return True, ""

    if tool == RESEARCH_TOOL_READ:
        if not (action.reference or "").strip():
            return False, "reference_required"
        if action.reference.startswith("commit:"):
            return False, "Commit records cannot be read as documents."
        if action.reference not in set(references):
            return False, "reference_not_authorized"
        if action.destination_id:
            allowed = {destination.id for destination in destinations}
            if action.destination_id not in allowed:
                return False, "destination_not_authorized"
        return True, ""

    return False, "unsupported_tool"


@dataclass(frozen=True)
class ResearchAction:
    """Búsqueda propuesta por el planner sobre un destino autorizado."""

    destination_id: str
    query: str


@dataclass(frozen=True)
class ResearchMemoryEntry:
    """Resumen efímero de una búsqueda ya ejecutada."""

    signature: str
    destination_id: str
    query: str
    hit_count: int
    references: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResearchPlanInput:
    """Lo que el planner ve: instrucción, catálogo cerrado y memoria efímera."""

    mode: str
    instruction: str
    destinations: tuple[AuthorizedDestination, ...]
    remaining_budget: int
    remaining_retrieval_budget: int = 0
    memory: tuple[ResearchMemoryEntry, ...] = ()
    db: object | None = None


@dataclass(frozen=True)
class ResearchPlan:
    """Acciones propuestas y, opcionalmente, una aclaración.

    Un plan sin acciones y sin aclaración significa que el planner está
    satisfecho y la investigación cierra con cobertura completa.
    """

    actions: tuple[ResearchAction, ...] = ()
    clarification: str | None = None
    research_questions: tuple[str, ...] = ()


class ResearchPlanner(Protocol):
    """Propone la siguiente tanda de búsquedas; nunca inventa destinos."""

    async def plan(self, input: ResearchPlanInput) -> ResearchPlan: ...


@dataclass(frozen=True)
class GuidedResearchResult:
    """Fuentes, uso de presupuesto, motivo de terminación y cobertura."""

    hits: tuple[SearchHit, ...]
    queries: tuple[str, ...]
    budget: int
    searches_used: int
    termination: str
    partial_coverage: bool
    clarification: str | None = None
    retrieval: str = "lexical"


def _hits_of(payload) -> list[SearchHit]:
    hits = getattr(payload, "hits", payload)
    if not hits:
        return []
    return list(hits)


def _merge_hits(hits: Sequence[SearchHit]) -> tuple[SearchHit, ...]:
    merged: dict[str, SearchHit] = {}
    for hit in hits:
        current = merged.get(hit.reference)
        if current is None or hit.score > current.score:
            merged[hit.reference] = hit
    ordered = sorted(merged.values(), key=lambda hit: (-hit.score, hit.path))
    return tuple(ordered[: max(1, settings.MAX_QUERY_RESULTS)])


class GuidedResearchService(Service):
    """Coordina una investigación acotada por presupuesto sobre destinos autorizados."""

    def __init__(self) -> None:
        super().__init__()

    @handle_service_errors
    async def research(
        self,
        mode: str,
        instruction: str,
        destinations: Sequence[AuthorizedDestination] | None,
        budget: int,
        *,
        search,
        planner,
        db=None,
    ) -> ServiceResult[GuidedResearchResult]:
        if isinstance(budget, float) and not budget.is_integer():
            return None, ValidationFailedError("The research budget must be an integer.")
        try:
            budget = int(budget)
        except (TypeError, ValueError):
            return None, ValidationFailedError("The research budget must be an integer.")
        if budget < 0:
            return None, ValidationFailedError("The research budget cannot be negative.")

        instruction = (instruction or "").strip()
        catalog = tuple(destinations or ())

        if not instruction or not catalog or budget == 0:
            if not instruction or not catalog:
                result = self._result(
                    termination=TERMINATION_CLARIFICATION,
                    clarification=DEFAULT_CLARIFICATION,
                    budget=budget,
                )
                emit_test_trace(
                    "research.completed",
                    termination=result.termination,
                    partial_coverage=result.partial_coverage,
                    searches_used=result.searches_used,
                    budget=result.budget,
                    clarification=result.clarification,
                    hit_count=0,
                    references=[],
                )
                return result, None
            result = self._result(
                termination=TERMINATION_BUDGET_EXHAUSTED,
                partial_coverage=True,
                budget=budget,
            )
            emit_test_trace(
                "research.completed",
                termination=result.termination,
                partial_coverage=result.partial_coverage,
                searches_used=result.searches_used,
                budget=result.budget,
                clarification=result.clarification,
                hit_count=0,
                references=[],
            )
            return result, None

        allowed = {destination.id: destination for destination in catalog}
        memory: list[ResearchMemoryEntry] = []
        signatures: set[str] = set()
        hits: list[SearchHit] = []
        queries: list[str] = []
        retrievals: list[str] = []
        remaining = budget
        termination = TERMINATION_COMPLETED

        while remaining > 0:
            emit_test_trace(
                "research.plan.request",
                mode=mode,
                instruction=instruction,
                remaining_budget=remaining,
                remaining_retrieval_budget=remaining,
                destination_ids=[destination.id for destination in catalog],
                destinations=[
                    {
                        "id": destination.id,
                        "scope": destination.scope,
                        "category": destination.category,
                        "area": destination.area,
                        "description": destination.description,
                    }
                    for destination in catalog
                ],
                memory=[
                    {
                        "destination_id": entry.destination_id,
                        "query": entry.query,
                        "hit_count": entry.hit_count,
                        "references": list(entry.references),
                    }
                    for entry in memory
                ],
            )
            plan = await planner.plan(
                ResearchPlanInput(
                    mode=mode,
                    instruction=instruction,
                    destinations=catalog,
                    remaining_budget=remaining,
                    remaining_retrieval_budget=remaining,
                    memory=tuple(memory),
                    db=db,
                )
            )
            if not isinstance(plan, ResearchPlan):
                # Fail-closed: un planner que viola el contrato no puede
                # reportarse como investigación completada con cobertura total.
                return None, ValidationFailedError(
                    "The research planner returned an invalid plan."
                )

            emit_test_trace(
                "research.plan.response",
                actions=[
                    {
                        "destination_id": action.destination_id,
                        "query": action.query,
                    }
                    for action in plan.actions
                    if isinstance(action, ResearchAction)
                ],
                clarification=plan.clarification,
                research_questions=list(plan.research_questions),
            )

            clarification = (plan.clarification or "").strip()
            if clarification:
                result = self._result(
                    termination=TERMINATION_CLARIFICATION,
                    clarification=clarification,
                    hits=hits,
                    queries=queries,
                    budget=budget,
                    partial_coverage=bool(queries),
                )
                emit_test_trace(
                    "research.completed",
                    termination=result.termination,
                    partial_coverage=result.partial_coverage,
                    searches_used=result.searches_used,
                    budget=result.budget,
                    clarification=result.clarification,
                    hit_count=len(result.hits),
                    references=[hit.reference for hit in result.hits],
                )
                return result, None

            proposed: list[ResearchAction] = []
            for action in plan.actions:
                if not isinstance(action, ResearchAction):
                    return None, ValidationFailedError(
                        "The research planner returned an invalid plan."
                    )
                if action.destination_id not in allowed:
                    return None, ValidationFailedError(
                        "The research planner proposed a destination outside "
                        "the authorized catalog."
                    )
                if not action.query.strip():
                    return None, ValidationFailedError(
                        "The research planner proposed an empty query."
                    )
                proposed.append(action)
            if not proposed:
                termination = TERMINATION_COMPLETED
                break

            accepted: list[ResearchAction] = []
            accepted_signatures: list[str] = []
            repeated = False
            for action in proposed:
                signature = action_signature(action.destination_id, action.query)
                if signature in signatures:
                    repeated = True
                    emit_test_trace(
                        "research.action.repeated",
                        destination_id=action.destination_id,
                        query=action.query,
                    )
                    break
                if len(accepted) >= remaining:
                    break
                signatures.add(signature)
                accepted.append(action)
                accepted_signatures.append(signature)

            if accepted:
                for action in accepted:
                    destination = allowed[action.destination_id]
                    emit_test_trace(
                        "retrieval.search.start",
                        destination_id=action.destination_id,
                        category=destination.category,
                        area=destination.area,
                        query=action.query.strip(),
                    )
                outcomes = await asyncio.gather(
                    *(
                        search.search(
                            action.query.strip(),
                            area=allowed[action.destination_id].area,
                            category=allowed[action.destination_id].category,
                            db=db,
                        )
                        for action in accepted
                    )
                )
                for action, signature, (payload, error) in zip(
                    accepted, accepted_signatures, outcomes
                ):
                    if error:
                        emit_test_trace(
                            "retrieval.search.failed",
                            destination_id=action.destination_id,
                            query=action.query.strip(),
                            error_code=getattr(error, "code", ""),
                        )
                        return None, error
                    action_hits = _hits_of(payload)
                    retrieval = getattr(payload, "retrieval", None)
                    if isinstance(retrieval, str) and retrieval:
                        retrievals.append(retrieval)
                    emit_test_trace(
                        "retrieval.search.result",
                        destination_id=action.destination_id,
                        query=action.query.strip(),
                        retrieval=retrieval or "",
                        hit_count=len(action_hits),
                        references=[hit.reference for hit in action_hits],
                        excerpts=[hit.excerpt for hit in action_hits],
                    )
                    hits.extend(action_hits)
                    queries.append(action.query.strip())
                    memory.append(
                        ResearchMemoryEntry(
                            signature=signature,
                            destination_id=action.destination_id,
                            query=action.query.strip(),
                            hit_count=len(action_hits),
                            references=tuple(
                                hit.reference for hit in action_hits
                            ),
                        )
                    )
                remaining -= len(accepted)

            if repeated:
                termination = TERMINATION_REPEATED_ACTION
                break
            if remaining == 0:
                termination = TERMINATION_BUDGET_EXHAUSTED
                break

        partial = termination in (
            TERMINATION_BUDGET_EXHAUSTED,
            TERMINATION_REPEATED_ACTION,
        )
        retrieval = (
            "semantic"
            if retrievals and all(value == "semantic" for value in retrievals)
            else "lexical"
        )
        result = self._result(
            termination=termination,
            partial_coverage=partial,
            hits=hits,
            queries=queries,
            budget=budget,
            retrieval=retrieval,
        )
        emit_test_trace(
            "research.completed",
            termination=result.termination,
            partial_coverage=result.partial_coverage,
            searches_used=result.searches_used,
            budget=result.budget,
            clarification=result.clarification,
            hit_count=len(result.hits),
            references=[hit.reference for hit in result.hits],
        )
        return result, None

    def _result(
        self,
        *,
        termination: str,
        partial_coverage: bool = False,
        clarification: str | None = None,
        hits: Sequence[SearchHit] = (),
        queries: Sequence[str] = (),
        budget: int,
        retrieval: str = "lexical",
    ) -> GuidedResearchResult:
        return GuidedResearchResult(
            hits=_merge_hits(hits),
            queries=tuple(queries),
            budget=budget,
            searches_used=len(queries),
            termination=termination,
            partial_coverage=partial_coverage,
            clarification=clarification,
            retrieval=retrieval,
        )
