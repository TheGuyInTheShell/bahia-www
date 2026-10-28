"""Clasificación de intención con JEV.

El adapter habla con JEV, pero el resto del backend solo conoce el
contrato ``ClassifierProvider``. Sin clave configurada el provider informa
disponibilidad nula de forma explícita: no hay fallback a otro modelo ni
interpretación silenciosa.
"""

from typing import Any

from core.config.settings import settings
from loguru import logger

from ..errors import (
    InvalidProviderOutputError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from ..providers.contracts import (
    ChoiceClassificationInput,
    ChoiceClassificationResult,
    ClassifierInput,
    ClassifierResult,
)
from ..providers.retry import ProviderFailure, call_with_retries

#: Prompt de sistema del clasificador. Siempre en inglés.
CLASSIFIER_SYSTEM_PROMPT = (
    "You classify the intent of a user's request in a collaborative workspace. "
    "Choose exactly one action from the allowed list. "
    "Never invent permissions, file paths, recipients or user identifiers. "
    "If the request is ambiguous, choose the action that asks for a choice. "
    "Your reasoning stays internal: the answer is only the selected action."
)


def classifier_instructions(locale: str = "") -> str:
    """Instrucciones del clasificador, en inglés.

    El idioma de la persona se declara aparte: el prompt sigue en inglés
    y lo que se pide al modelo —una aclaración— se devuelve en el idioma
    de quien pregunta.
    """
    if not locale:
        return CLASSIFIER_SYSTEM_PROMPT
    return (
        f"{CLASSIFIER_SYSTEM_PROMPT} "
        f"The person writes in '{locale}'. If the action requires asking for a "
        f"choice, phrase that question in '{locale}'."
    )


class JevClassifierProvider:
    """Clasificador sobre el SDK oficial de JEV."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._api_key = api_key if api_key is not None else settings.JEV_API_KEY
        self._model = model if model is not None else settings.JEV_MODEL
        self._client: Any = None

    @property
    def available(self) -> bool:
        """¿Hay credenciales configuradas?"""
        return bool(self._api_key)

    def _build_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._api_key:
            raise ProviderUnavailableError("JEV is not configured.")
        try:
            from typesafe_sdk import AsyncTypeSafeClient
        except ImportError as exc:  # pragma: no cover — dependencia declarada
            raise ProviderUnavailableError(
                "typesafe-sdk is not installed."
            ) from exc

        kwargs: dict[str, Any] = {"api_key": self._api_key}
        if self._model:
            kwargs["model"] = self._model
        self._client = AsyncTypeSafeClient(**kwargs)
        return self._client

    async def classify(self, input: ClassifierInput) -> ClassifierResult:
        """Clasifica la intención de una petición."""
        if not self.available:
            raise ProviderUnavailableError("JEV is not configured.")

        client = self._build_client()
        questions = {
            "action": {
                "type": "choice",
                "instructions": classifier_instructions(input.locale),
                "criteria": {
                    action: f"Use the '{action}' action." for action in input.allowed_actions
                },
            }
        }

        async def call() -> ClassifierResult:
            response = await client.system_one(
                state=input.instruction,
                questions=questions,
            )
            return self._parse(response, input.allowed_actions)

        try:
            return await call_with_retries(call, on_provider_error=self._translate)
        except ProviderFailure as exc:  # pragma: no cover — defensa
            raise self._translate(exc.error) from exc.error

    def _parse(self, response: Any, allowed_actions: tuple[str, ...]) -> ClassifierResult:
        answers = getattr(response, "answers", None) or {}
        answer = answers.get("action")
        if answer is None:
            raise InvalidProviderOutputError(
                "The classifier did not answer the action question."
            )

        choice = getattr(answer, "choice", None)
        confidence = getattr(answer, "confidence", None)
        if choice is None or confidence is None:
            raise InvalidProviderOutputError(
                "The classifier answer is missing the choice or the confidence."
            )
        if choice not in allowed_actions:
            raise InvalidProviderOutputError(
                f"The classifier returned '{choice}', which is not an allowed action."
            )
        try:
            confidence_value = float(confidence)
        except (TypeError, ValueError) as exc:
            raise InvalidProviderOutputError(
                "The classifier confidence is not a number."
            ) from exc

        return ClassifierResult(
            action=choice,
            confidence=confidence_value,
            reason_codes=("classified",),
        )

    async def classify_choice(
        self, input: ChoiceClassificationInput
    ) -> ChoiceClassificationResult:
        """Elige una opción de un catálogo cerrado que ya construyó el backend."""
        if not self.available:
            raise ProviderUnavailableError("JEV is not configured.")

        client = self._build_client()
        descriptions = dict(input.descriptions)
        questions = {
            "choice": {
                "type": "choice",
                "instructions": input.system_instructions,
                "criteria": {
                    choice: descriptions.get(choice) or f"Use the '{choice}' choice."
                    for choice in input.choices
                },
            }
        }

        async def call() -> ChoiceClassificationResult:
            response = await client.system_one(
                state=input.instruction,
                questions=questions,
            )
            return self._parse_choice(response, input.choices)

        try:
            return await call_with_retries(call, on_provider_error=self._translate)
        except ProviderFailure as exc:  # pragma: no cover — defensa
            raise self._translate(exc.error) from exc.error

    def _parse_choice(
        self, response: Any, choices: tuple[str, ...]
    ) -> ChoiceClassificationResult:
        answers = getattr(response, "answers", None) or {}
        answer = answers.get("choice")
        if answer is None:
            raise InvalidProviderOutputError(
                "The classifier did not answer the choice question."
            )

        choice = getattr(answer, "choice", None)
        confidence = getattr(answer, "confidence", None)
        if choice is None or confidence is None:
            raise InvalidProviderOutputError(
                "The classifier answer is missing the choice or the confidence."
            )
        if choice not in choices:
            raise InvalidProviderOutputError(
                f"The classifier returned '{choice}', which is not an allowed choice."
            )
        try:
            confidence_value = float(confidence)
        except (TypeError, ValueError) as exc:
            raise InvalidProviderOutputError(
                "The classifier confidence is not a number."
            ) from exc
        if not 0 <= confidence_value <= 1:
            raise InvalidProviderOutputError(
                "The classifier confidence must be between 0 and 1."
            )

        return ChoiceClassificationResult(choice=choice, confidence=confidence_value)

    def _translate(self, error: Exception) -> Exception:
        """Convierte la excepción del SDK en un error de dominio estable."""
        if isinstance(
            error, ProviderUnavailableError | ProviderTimeoutError | InvalidProviderOutputError
        ):
            return error

        name = type(error).__name__
        text = str(error).lower()
        logger.warning(f"[classifier] provider error: {name}: {error}")

        if "rate" in text and "limit" in text:
            return RateLimitedError("The classifier provider is rate limited.")
        if "timeout" in text or "timed out" in text:
            return ProviderTimeoutError("The classifier provider timed out.")
        if "connect" in text or "network" in text or "unavailable" in text:
            return ProviderUnavailableError("The classifier provider is unreachable.")
        return InvalidProviderOutputError(
            f"The classifier provider returned an unusable output ({name})."
        )
