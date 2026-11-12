"""Planificador JEV de investigación guiada, respaldado por el modelo configurado.

El planner recibe la instrucción, el catálogo que el backend ya autorizó, la
evidencia recuperada y las iteraciones restantes, y devuelve un plan
estructurado. No concede permisos ni amplía límites: el backend valida cada
ID contra el catálogo y el coordinador acota las acciones al presupuesto.
Sin un modelo configurado no hay selección léxica de respaldo: la operación
falla de forma explícita.
"""

from ...ai.classifier.openrouter import configured_research_planner_provider
from ...ai.providers.contracts import (
    ResearchMemorySummary,
    ResearchPlanningAction,
    ResearchPlanningInput,
    ResearchPlanningResult,
    ResearchToolReviewInput,
    ResearchToolReviewResult,
    ResearchVerificationInput,
    ResearchVerificationResult,
    resolve_language,
)
from ..exceptions import ValidationFailedError
from .guided import (
    DEFAULT_CLARIFICATION,
    ResearchAction,
    ResearchPlan,
    ResearchPlanInput,
)


def localized_clarification(language: str = "") -> str:
    if (language or "").lower().startswith("es"):
        return "¿Sobre qué área de conocimiento quieres consultar?"
    return "Which knowledge area would you like to research?"


def resolve_clarification(
    clarification: str | None, language: str = ""
) -> str | None:
    """Localiza el marcador del coordinador sin tocar copias ya localizadas."""
    if clarification is None:
        return None
    if clarification == DEFAULT_CLARIFICATION:
        return localized_clarification(language)
    return clarification


class JevResearchPlanner:
    """Propone búsquedas sobre destinos ya autorizados mediante el modelo JEV."""

    def __init__(self, provider=None) -> None:
        self._provider = provider

    async def plan(self, input: ResearchPlanInput) -> ResearchPlan:
        provider = self._provider
        if provider is None:
            provider = await configured_research_planner_provider(db=input.db)

        result = await provider.plan_research(
            ResearchPlanningInput(
                mode=input.mode,
                instruction=input.instruction,
                destinations=tuple(input.destinations),
                remaining_budget=input.remaining_budget,
                remaining_retrieval_budget=input.remaining_retrieval_budget,
                locale=resolve_language(None, input.instruction),
                memory=tuple(
                    ResearchMemorySummary(
                        destination_id=entry.destination_id,
                        query=entry.query,
                        hit_count=entry.hit_count,
                        references=tuple(entry.references),
                    )
                    for entry in input.memory
                ),
            )
        )
        if not isinstance(result, ResearchPlanningResult):
            raise ValidationFailedError(
                "The research planner returned an invalid plan."
            )

        allowed = {destination.id for destination in input.destinations}
        actions: list[ResearchAction] = []
        for action in result.actions:
            if (
                not isinstance(action, ResearchPlanningAction)
                or action.destination_id not in allowed
            ):
                raise ValidationFailedError(
                    "The research planner proposed a destination outside the "
                    "authorized catalog."
                )
            query = (action.query or "").strip()
            if not query:
                raise ValidationFailedError(
                    "The research planner proposed an empty query."
                )
            actions.append(ResearchAction(action.destination_id, query))

        retrieval_budget = (
            input.remaining_retrieval_budget or input.remaining_budget
        )
        limit = max(0, retrieval_budget)
        if input.mode == "find":
            limit = min(1, limit)
        actions = actions[:limit]
        questions = tuple(
            question.strip()
            for question in result.research_questions
            if isinstance(question, str) and question.strip()
        )
        clarification = (result.clarification or "").strip() or None
        return ResearchPlan(
            actions=tuple(actions),
            clarification=clarification,
            research_questions=questions,
        )

    async def review_tool_action(
        self, input: ResearchToolReviewInput, *, db=None
    ) -> ResearchToolReviewResult:
        """Delega el juicio exacto de una herramienta al proveedor JEV."""
        provider = await self.specialist_provider(db=db)
        result = await provider.review_research_tool(input)
        if not isinstance(result, ResearchToolReviewResult):
            raise ValidationFailedError(
                "The research planner returned an invalid tool review."
            )
        return result

    async def verify(
        self, input: ResearchVerificationInput, *, db=None
    ) -> ResearchVerificationResult:
        """Delega la verificación de suficiencia al proveedor JEV."""
        provider = await self.specialist_provider(db=db)
        result = await provider.verify_research(input)
        if not isinstance(result, ResearchVerificationResult):
            raise ValidationFailedError(
                "The research planner returned an invalid verification."
            )
        return result

    async def specialist_provider(self, *, db=None):
        """Proveedor configurado para el especialista y el jurado."""
        return self._provider or await configured_research_planner_provider(
            db=db
        )
