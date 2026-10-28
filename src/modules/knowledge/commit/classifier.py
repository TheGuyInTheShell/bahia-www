"""Clasificación del destino de un commit a Knowledge.

JEV recibe solo opciones que el backend ya construyó: los tipos OKF
promocionables y las áreas existentes de una categoría, con el alcance que
declara su ``index.md``. El backend sigue siendo quien valida el destino y
confirma el commit; este módulo no decide permisos ni rutas.
"""

from ...ai.providers.contracts import (
    ChoiceClassificationInput,
    ChoiceClassificationResult,
)
from .constants import PROMOTABLE_TYPES
from .schemas import AreaChoice

#: Instrucciones del clasificador de tipo. Siempre en inglés.
TYPE_SYSTEM_PROMPT = (
    "You classify one OKF Markdown document into exactly one document type. "
    "Choose only from these types: {types}. "
    "A definition explains what something is; a workflow explains how a concept "
    "or technology is applied in the company; a report records findings; a "
    "decision records a choice and its rationale; an artifact is a concrete "
    "deliverable or reference. "
    "Never invent a type. Reason internally and answer only with the chosen type."
)

#: Instrucciones del clasificador de área. Siempre en inglés.
AREA_SYSTEM_PROMPT = (
    "You choose the Knowledge area that should receive one OKF document. "
    "Each choice is an existing area of the category '{category}' and its "
    "description states the scope that area covers. "
    "Choose the single area whose scope matches the document. "
    "Never invent an area. Reason internally and answer only with the chosen area."
)


class KnowledgeCommitClassifier:
    """Clasifica tipo y área sobre catálogos cerrados que arma el backend."""

    def __init__(self, provider=None) -> None:
        self._provider = provider

    def _provider_instance(self):
        if self._provider is None:
            from ...ai.classifier.services import JevClassifierProvider

            self._provider = JevClassifierProvider()
        return self._provider

    async def classify_type(
        self,
        content: str,
        *,
        locale: str = "",
        operation_id: str = "",
    ) -> ChoiceClassificationResult:
        """Elige el tipo OKF del documento entre los promocionables."""
        return await self._provider_instance().classify_choice(
            ChoiceClassificationInput(
                instruction=content,
                choices=PROMOTABLE_TYPES,
                system_instructions=TYPE_SYSTEM_PROMPT.format(
                    types=", ".join(PROMOTABLE_TYPES)
                ),
                locale=locale,
                operation_id=operation_id,
            )
        )

    async def classify_area(
        self,
        content: str,
        *,
        category: str,
        areas: tuple[AreaChoice, ...],
        locale: str = "",
        operation_id: str = "",
    ) -> ChoiceClassificationResult:
        """Elige el área del documento entre las existentes en la categoría."""
        if not areas:
            raise ValueError("An area classification needs at least one area.")
        return await self._provider_instance().classify_choice(
            ChoiceClassificationInput(
                instruction=content,
                choices=tuple(area.area for area in areas),
                descriptions=tuple((area.area, area.description) for area in areas),
                system_instructions=AREA_SYSTEM_PROMPT.format(category=category),
                locale=locale,
                operation_id=operation_id,
            )
        )
