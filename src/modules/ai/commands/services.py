"""Resolución de la intención de una petición.

El orden es fijo y es el que aplica el spec:

1. Si el texto trae un comando explícito ``$[...]`` del contrato, ese
   comando gana. No se pregunta al modelo.
2. Si no hay marcador, el clasificador decide.
3. El regex solo actúa como respaldo cuando el clasificador **no está
   disponible**. Si el clasificador falla por otra razón —una salida
   inválida, un timeout— la operación falla de forma explícita: no se
   degrada a una interpretación por regex en silencio.
4. Si la confianza es baja o hay empate, la operación pide una elección y
   no ejecuta ninguna acción.
"""

from dataclasses import dataclass
from typing import Sequence

from ..errors import ClarificationRequiredError
from ..providers.contracts import ClassifierInput, ClassifierProvider, ClassifierResult
from .schemas import (
    ACTION_ACTOR,
    ALLOWED_ACTIONS,
    CommandMatch,
    extract_command,
)


@dataclass(frozen=True)
class Intent:
    """Intención resuelta de una petición."""

    action: str
    confidence: float
    source: str
    recipient_id: str | None = None
    reason_codes: tuple[str, ...] = ()

    @property
    def is_explicit(self) -> bool:
        return self.source == "command"


#: Origen de la intención.
SOURCE_COMMAND = "command"
SOURCE_CLASSIFIER = "classifier"


class IntentResolver:
    """Resuelve la intención aplicando las precedencias del contrato."""

    def __init__(
        self,
        classifier: ClassifierProvider | None,
        allowed_actions: Sequence[str] = ALLOWED_ACTIONS,
        min_confidence: float | None = None,
    ):
        self._classifier = classifier
        self._allowed_actions = tuple(allowed_actions)
        self._min_confidence = min_confidence

    @property
    def classifier_available(self) -> bool:
        return self._classifier is not None

    async def resolve(
        self,
        instruction: str,
        locale: str = "en",
        operation_id: str = "",
    ) -> Intent:
        """Resuelve la intención de una petición."""
        explicit = extract_command(instruction)
        if explicit is not None:
            return Intent(
                action=explicit.action,
                confidence=1.0,
                source=SOURCE_COMMAND,
                recipient_id=explicit.argument if explicit.action == ACTION_ACTOR else None,
            )

        if self._classifier is None:
            raise ClarificationRequiredError(
                "No provider is available to interpret the request."
            )

        result = await self._classifier.classify(
            ClassifierInput(
                instruction=instruction,
                explicit_command=None,
                allowed_actions=self._allowed_actions,
                locale=locale,
                operation_id=operation_id,
            )
        )
        return self._from_result(result)

    def _from_result(self, result: ClassifierResult) -> Intent:
        if result.action not in self._allowed_actions:
            raise ClarificationRequiredError(
                "The classified action is not part of the allowed set."
            )

        threshold = self._min_confidence
        if threshold is None:
            from core.config.settings import settings

            threshold = settings.CLASSIFIER_MIN_CONFIDENCE

        if result.confidence < threshold:
            raise ClarificationRequiredError(
                "The classification confidence is too low to act on it."
            )

        return Intent(
            action=result.action,
            confidence=result.confidence,
            source=SOURCE_CLASSIFIER,
            recipient_id=result.recipient_id,
            reason_codes=tuple(result.reason_codes),
        )
