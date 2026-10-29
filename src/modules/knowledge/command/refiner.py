"""Refinador del comando explícito con el modelo configurado en Options.

El modelo recibe la burbuja original y el problema detectado, y devuelve el
mismo comando en la forma parseable. El backend valida siempre la salida con
el parser determinista: el modelo no decide permisos, destinos ni consultas.
"""

import json

import httpx
from loguru import logger

from core.config.settings import settings

from ...ai.constants import DEFAULT_OPENROUTER_BASE_URL
from ...ai.errors import (
    InvalidProviderOutputError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)

#: Instrucciones del refinador. Siempre en inglés.
REFINER_SYSTEM_PROMPT = (
    "You rewrite one bah-ia retrieval command into its exact parseable shape. "
    "Keep the person's query text, its language and its meaning; never add "
    "facts, destinations, folders or permissions. "
    "The accepted shape is: the command alone on the first line —exactly one "
    "of `$[search]`, `$[search:one]` or `$[find]`— and the non-empty query on "
    "the next line inside `<query>...</query>`. "
    "An optional area filter is `<query area=\"slug\">...</query>`. "
    "Never put the query on the command line, never omit or rename the "
    "`<query>` tags, and never change the command. "
    "Return exactly one JSON object with a single `command` string field and "
    "no commentary."
)

#: Contrato de salida estructurada del proveedor.
REFINER_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "knowledge_command",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
}


class OpenRouterCommandRefiner:
    """Reescribe el comando con el modelo de chat configurado en OpenRouter."""

    def __init__(
        self,
        model: str = "",
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        client=None,
    ) -> None:
        self._model = model
        self._base_url = base_url or DEFAULT_OPENROUTER_BASE_URL
        self._api_key = api_key if api_key is not None else settings.OPENROUTER_API_KEY
        self._timeout = timeout if timeout is not None else settings.LLM_TIMEOUT_SECONDS
        self._client = client

    @property
    def available(self) -> bool:
        return bool(self._api_key and self._model)

    async def refine(
        self,
        content: str,
        problem: str,
        *,
        locale: str = "",
        operation_id: str = "",
    ) -> str:
        if not self.available:
            raise ProviderUnavailableError(
                "The command refiner model is not configured."
            )

        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": REFINER_RESPONSE_FORMAT,
            "messages": [
                {"role": "system", "content": REFINER_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"reply": content, "problem": problem, "locale": locale},
                        ensure_ascii=False,
                    ),
                },
            ],
        }
        response = await self._post(payload)
        return self._parse(response)

    async def _post(self, payload: dict) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            if self._client is not None:
                return await self._client.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                return await client.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
        except Exception as error:  # noqa: BLE001 — error de transporte
            raise self._translate(error) from error

    @staticmethod
    def _parse(response: httpx.Response) -> str:
        if response.status_code == 429:
            raise RateLimitedError("The command refiner is rate limited.")
        if response.status_code >= 500:
            raise ProviderUnavailableError("The command refiner is unavailable.")
        if response.status_code >= 400:
            raise InvalidProviderOutputError(
                "The command refiner rejected the request."
            )
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            command = json.loads(content)["command"]
        except (KeyError, IndexError, TypeError, ValueError) as error:
            logger.warning("[knowledge-command] refiner invalid output")
            raise InvalidProviderOutputError(
                "The command refiner did not return a command."
            ) from error
        if not isinstance(command, str) or not command.strip():
            raise InvalidProviderOutputError(
                "The command refiner returned an empty command."
            )
        return command.strip()

    @staticmethod
    def _translate(error: Exception) -> Exception:
        text = str(error).lower()
        name = type(error).__name__.lower()
        if "timeout" in text or "timeout" in name:
            return ProviderTimeoutError("The command refiner timed out.")
        return ProviderUnavailableError("The command refiner is unreachable.")


async def configured_command_refiner(db=None, cache=None) -> OpenRouterCommandRefiner:
    """Adapter del modelo guardado en Options; nunca fija un modelo en código."""
    from ...ai.configuration import AIConfigurationService

    configuration, error = await AIConfigurationService().get_openrouter_settings(
        db=db, cache=cache
    )
    if error or configuration is None:
        raise ProviderUnavailableError("The command refiner model is not configured.")
    return OpenRouterCommandRefiner(
        model=configuration.classifier_model,
        base_url=configuration.base_url,
    )
