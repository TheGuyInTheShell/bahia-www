"""Clasificador de intención compatible con OpenRouter."""

import json
from typing import Any

from core.config.settings import settings
from ..constants import DEFAULT_OPENROUTER_BASE_URL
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


class OpenRouterClassifierProvider:
    """Implementa ClassifierProvider mediante el endpoint chat de OpenRouter."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        client: Any = None,
    ):
        self._api_key = api_key if api_key is not None else settings.OPENROUTER_API_KEY
        self._model = model
        self._base_url = base_url if base_url is not None else DEFAULT_OPENROUTER_BASE_URL
        self._client = client

    @property
    def available(self) -> bool:
        return bool(self._api_key and self._model)

    def _build_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.available:
            raise ProviderUnavailableError("OpenRouter classifier is not configured.")
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:  # pragma: no cover - dependencia declarada
            raise ProviderUnavailableError("The OpenAI SDK is not installed.") from exc
        self._client = AsyncOpenAI(api_key=self._api_key, base_url=self._base_url)
        return self._client

    async def classify(self, input: ClassifierInput) -> ClassifierResult:
        if not self.available:
            raise ProviderUnavailableError("OpenRouter classifier is not configured.")
        client = self._build_client()
        allowed = ", ".join(input.allowed_actions)
        user_payload = json.dumps(
            {
                "instruction": input.instruction,
                "allowed_actions": input.allowed_actions,
                "locale": input.locale,
            },
            ensure_ascii=False,
        )

        async def call() -> ClassifierResult:
            try:
                response = await client.chat.completions.create(
                    model=self._model,
                    temperature=0,
                    response_format={"type": "json_object"},
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "Classify the user's intent. Return only a JSON object with "
                                '"action" and numeric "confidence". Choose exactly one action '
                                f"from this allowlist: {allowed}. Never invent actions or permissions."
                            ),
                        },
                        {"role": "user", "content": user_payload},
                    ],
                )
                content = response.choices[0].message.content
                return self._parse(content, input.allowed_actions)
            except (InvalidProviderOutputError, ProviderTimeoutError, ProviderUnavailableError, RateLimitedError):
                raise
            except Exception as exc:  # noqa: BLE001 - SDK errors mapped to domain errors
                mapped = self._translate(exc)
                retryable = isinstance(mapped, (ProviderTimeoutError, ProviderUnavailableError, RateLimitedError))
                raise ProviderFailure(mapped, retryable=retryable) from exc

        try:
            return await call_with_retries(call, on_provider_error=self._translate)
        except ProviderFailure as exc:  # pragma: no cover - defensa
            raise exc.error from exc.error

    @staticmethod
    def _parse(content: str | None, allowed_actions: tuple[str, ...]) -> ClassifierResult:
        try:
            payload = json.loads(content or "")
        except (TypeError, ValueError) as exc:
            raise InvalidProviderOutputError("OpenRouter returned invalid classifier JSON.") from exc
        if not isinstance(payload, dict):
            raise InvalidProviderOutputError("OpenRouter classifier output must be a JSON object.")
        action = payload.get("action")
        confidence = payload.get("confidence")
        if action not in allowed_actions or isinstance(confidence, bool):
            raise InvalidProviderOutputError("OpenRouter returned an action outside the allowlist.")
        try:
            confidence = float(confidence)
        except (TypeError, ValueError) as exc:
            raise InvalidProviderOutputError("OpenRouter confidence must be numeric.") from exc
        if not 0 <= confidence <= 1:
            raise InvalidProviderOutputError("OpenRouter confidence must be between 0 and 1.")
        return ClassifierResult(action=action, confidence=confidence, reason_codes=("classified",))

    async def classify_choice(
        self, input: ChoiceClassificationInput
    ) -> ChoiceClassificationResult:
        """Elige una opción de un catálogo cerrado que ya construyó el backend."""
        if not self.available:
            raise ProviderUnavailableError("OpenRouter classifier is not configured.")
        client = self._build_client()
        descriptions = dict(input.descriptions)
        allowed = ", ".join(input.choices)
        user_payload = json.dumps(
            {
                "instruction": input.instruction,
                "choices": {
                    choice: descriptions.get(choice, "") for choice in input.choices
                },
                "locale": input.locale,
            },
            ensure_ascii=False,
        )

        async def call() -> ChoiceClassificationResult:
            try:
                response = await client.chat.completions.create(
                    model=self._model,
                    temperature=0,
                    response_format={"type": "json_object"},
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                f"{input.system_instructions} "
                                "Return only one JSON object with a \"choice\" field "
                                "and a numeric \"confidence\" between 0 and 1. "
                                f"Choose exactly one of: {allowed}. "
                                "Never invent a choice."
                            ).strip(),
                        },
                        {"role": "user", "content": user_payload},
                    ],
                )
                content = response.choices[0].message.content
                return self._parse_choice(content, input.choices)
            except (InvalidProviderOutputError, ProviderTimeoutError, ProviderUnavailableError, RateLimitedError):
                raise
            except Exception as exc:  # noqa: BLE001 - SDK errors mapped to domain errors
                mapped = self._translate(exc)
                retryable = isinstance(mapped, (ProviderTimeoutError, ProviderUnavailableError, RateLimitedError))
                raise ProviderFailure(mapped, retryable=retryable) from exc

        try:
            return await call_with_retries(call, on_provider_error=self._translate)
        except ProviderFailure as exc:  # pragma: no cover - defensa
            raise exc.error from exc.error

    @staticmethod
    def _parse_choice(
        content: str | None, choices: tuple[str, ...]
    ) -> ChoiceClassificationResult:
        try:
            payload = json.loads(content or "")
        except (TypeError, ValueError) as exc:
            raise InvalidProviderOutputError("OpenRouter returned invalid classifier JSON.") from exc
        if not isinstance(payload, dict):
            raise InvalidProviderOutputError("OpenRouter classifier output must be a JSON object.")
        choice = payload.get("choice")
        confidence = payload.get("confidence")
        if choice not in choices or isinstance(confidence, bool):
            raise InvalidProviderOutputError("OpenRouter returned a choice outside the catalog.")
        try:
            confidence = float(confidence)
        except (TypeError, ValueError) as exc:
            raise InvalidProviderOutputError("OpenRouter confidence must be numeric.") from exc
        if not 0 <= confidence <= 1:
            raise InvalidProviderOutputError("OpenRouter confidence must be between 0 and 1.")
        return ChoiceClassificationResult(choice=choice, confidence=confidence)

    @staticmethod
    def _translate(error: Exception) -> Exception:
        if isinstance(error, (InvalidProviderOutputError, ProviderTimeoutError, ProviderUnavailableError, RateLimitedError)):
            return error
        text = str(error).lower()
        name = type(error).__name__.lower()
        logger.warning(f"[classifier] OpenRouter error: {name}")
        if "rate" in text and "limit" in text or "ratelimit" in name:
            return RateLimitedError("The OpenRouter classifier is rate limited.")
        if "timeout" in text or "timeout" in name:
            return ProviderTimeoutError("The OpenRouter classifier timed out.")
        if "connect" in text or "network" in text or "connection" in name:
            return ProviderUnavailableError("The OpenRouter classifier is unreachable.")
        return InvalidProviderOutputError("OpenRouter returned an unusable classifier response.")


def configured_classifier_provider(configuration=None) -> OpenRouterClassifierProvider:
    """Construye el adapter con selección no secreta leída desde Options."""
    return OpenRouterClassifierProvider(
        model=configuration.classifier_model if configuration else None,
        base_url=configuration.base_url if configuration else None,
    )
