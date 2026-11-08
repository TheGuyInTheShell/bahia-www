"""Planificador de investigación guiada sobre un catálogo cerrado.

Misma regla de afinidad cerrada que ``JevDestinationSelector``: puntúa
cada destino autorizado por solape léxico con la instrucción y nunca
propone un destino fuera del catálogo ni repite una acción ya
ejecutada. Si ningún destino se distingue lo suficiente, pide
aclaración y no busca. Es determinista: no llama a ningún proveedor.
"""

import re
import unicodedata

from ...ai.providers.contracts import AuthorizedDestination, resolve_language
from .guided import (
    DEFAULT_CLARIFICATION,
    ResearchAction,
    ResearchPlan,
    ResearchPlanInput,
    action_signature,
)

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)

DESTINATION_SELECTION_MIN_CONFIDENCE = 0.8
"""Confianza mínima de afinidad para proponer un destino en la investigación guiada.

Es un umbral de selección sobre el catálogo cerrado, con regla de afinidad
determinista. No es ``CLASSIFIER_MIN_CONFIDENCE``: ese valor pertenece al
clasificador de contenido y a la decisión de promoción, no a la propuesta
de destinos de la investigación.
"""


def _terms(text: str) -> set[str]:
    """Términos normalizados: caso, acentos y plural llano simétrico."""
    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    normalized = "".join(
        char
        for char in unicodedata.normalize("NFD", normalized)
        if unicodedata.category(char) != "Mn"
    )
    return {
        word[:-1] if len(word) > 3 and word.endswith("s") else word
        for word in _WORD.findall(normalized)
    }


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
    """Propone búsquedas sobre destinos ya autorizados."""

    def __init__(self, threshold: float | None = None) -> None:
        self._threshold = (
            threshold if threshold is not None else DESTINATION_SELECTION_MIN_CONFIDENCE
        )

    async def plan(self, input: ResearchPlanInput) -> ResearchPlan:
        terms = _terms(input.instruction)
        if not terms or not input.destinations:
            return ResearchPlan(clarification=self._clarify(input.instruction))

        scored: list[tuple[float, AuthorizedDestination]] = []
        for destination in input.destinations:
            haystack = " ".join(
                (destination.category, destination.area, destination.description)
            ).lower()
            words = _terms(haystack)
            overlap = len(terms & words)
            scored.append((overlap / max(1, len(terms)), destination))
        scored.sort(key=lambda item: (-item[0], item[1].id))

        best = scored[0][0]
        if best < self._threshold:
            return ResearchPlan(clarification=self._clarify(input.instruction))

        minimum = max(self._threshold, best * DESTINATION_SELECTION_MIN_CONFIDENCE)
        selected = [destination for score, destination in scored if score >= minimum]

        query = input.instruction.strip()
        searched = {entry.signature for entry in input.memory}
        actions: list[ResearchAction] = []
        for destination in selected:
            if len(actions) >= max(1, input.remaining_budget):
                break
            signature = action_signature(destination.id, query)
            if signature in searched:
                continue
            actions.append(ResearchAction(destination.id, query))

        if not actions:
            # Todo lo que había que proponer ya está en la memoria: el
            # planificador está satisfecho.
            return ResearchPlan()
        return ResearchPlan(actions=tuple(actions))

    @staticmethod
    def _clarify(instruction: str) -> str:
        language = resolve_language(None, instruction)
        return localized_clarification(language)
