"""Normalización de documentos de commit con el modelo de lenguaje configurado.

El modelo solo reescribe la estructura: produce un documento OKF válido a
partir del texto del chat sin añadir hechos. El backend valida después el
resultado con reglas deterministas, y la resolución de categoría y área
sigue siendo suya.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import httpx
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_db
from core.lib.debug import preview, trace
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..configuration import AIConfigurationService
from ..errors import (
    InvalidProviderOutputError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)

#: Instrucciones del normalizador. Siempre en inglés.
NORMALIZER_SYSTEM_PROMPT = (
    "You convert a chat answer into one OKF Markdown document. "
    "Preserve the author's meaning, language and facts exactly: never add, "
    "remove or infer information, examples, names, numbers or claims. "
    "You may only fix structure: place the YAML frontmatter inside the two "
    "`---` delimiter lines, keep exactly one `type`, `title` and "
    "`description` field, and use the body Markdown already present. "
    "{type_rule} "
    "Derive `title` and `description` from the "
    "existing content when they are missing; do not invent a new subject. "
    "Never wrap the document in code fences, never add commentary, and never "
    "claim the document was saved."
)

#: Instrucciones de una corrección. Solo estructura: el contenido no cambia.
REPAIR_PROMPT = (
    "Your previous document did not satisfy the OKF schema. "
    "Correct only the listed problems and return the whole document again. "
    "Keep the same facts, meaning and language as the original chat answer; "
    "do not add, remove or rewrite information, and do not change the "
    "document's subject. Do not change `type` unless the problem is an "
    "unsupported type; if you must change it, use one of: {types}. "
    "Problems: {issues}"
)

#: Contrato de salida estructurada del proveedor.
NORMALIZER_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "okf_document",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"document": {"type": "string"}},
            "required": ["document"],
        },
    },
}


@dataclass(frozen=True)
class CommitNormalization:
    """Documento listo para validar, con el modelo que lo produjo."""

    content: str
    model: str
    applied: bool


class CommitNormalizerProvider:
    """Cliente mínimo de chat completions para normalizar un documento."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        client: httpx.AsyncClient | None = None,
        timeout: float = 45.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._client = client
        self._timeout = timeout

    @property
    def available(self) -> bool:
        return bool(self._api_key and self._model)

    async def normalize(
        self,
        content: str,
        *,
        previous: str = "",
        issues: Sequence[Mapping[str, str]] = (),
        allowed_types: Sequence[str] = (),
    ) -> str:
        if not self.available:
            raise ProviderUnavailableError("The commit normalizer is not configured.")

        payload = {
            "model": self._model,
            "temperature": 0,
            "messages": self._messages(content, previous, issues, allowed_types),
            "response_format": NORMALIZER_RESPONSE_FORMAT,
        }
        trace(
            "normalizer.request",
            model=self._model,
            repair=bool(previous and issues),
            issue_codes=[issue.get("code", "") for issue in issues],
            allowed_types=list(allowed_types),
        )
        try:
            response = await self._post(payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("The commit normalizer timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                "The commit normalizer is not reachable."
            ) from exc

        if response.status_code == 429:
            raise RateLimitedError("The commit normalizer reached its rate limit.")
        if response.status_code >= 400:
            raise ProviderUnavailableError(
                f"The commit normalizer rejected the request ({response.status_code})."
            )
        if settings.DEBUG_TRACE:
            trace("normalizer.response", **self._diagnostics(response))
        return self._parse(response)

    @staticmethod
    def _diagnostics(response: httpx.Response) -> dict:
        """Forma de la respuesta del proveedor, sin credenciales ni documentos completos."""
        limit = settings.DEBUG_TRACE_CHARS
        fields: dict = {"status": response.status_code}
        try:
            payload = response.json()
        except ValueError:
            fields["body_preview"] = preview(response.text, limit=limit)
            return fields
        if not isinstance(payload, dict):
            fields["payload_type"] = type(payload).__name__
            return fields

        fields["top_keys"] = sorted(payload)
        fields["model"] = payload.get("model", "")
        choices = payload.get("choices")
        fields["choice_count"] = len(choices) if isinstance(choices, list) else 0
        choice = choices[0] if isinstance(choices, list) and choices else {}
        if not isinstance(choice, dict):
            choice = {}
        fields["finish_reason"] = choice.get("finish_reason", "")
        message = choice.get("message") or {}
        if not isinstance(message, dict):
            message = {}
        fields["message_keys"] = sorted(message)

        content = message.get("content")
        fields["content_type"] = (
            "string"
            if isinstance(content, str)
            else "null"
            if content is None
            else type(content).__name__
        )
        if isinstance(content, str):
            fields["content_length"] = len(content)
            fields["content_preview"] = preview(content, limit=limit)
        refusal = message.get("refusal")
        if refusal:
            fields["refusal"] = preview(str(refusal), limit=limit)
        return fields

    @staticmethod
    def _messages(
        content: str,
        previous: str,
        issues: Sequence[Mapping[str, str]],
        allowed_types: Sequence[str],
    ) -> list[dict[str, str]]:
        """Conversación del normalizador: la respuesta y, si toca, la corrección.

        La corrección encadena el documento anterior y los motivos exactos,
        así el modelo corrige lo que falló y no reescribe el contenido.
        """
        type_rule = (
            f"`type` must be one of: {', '.join(allowed_types)}."
            if allowed_types
            else "`type` must be a supported OKF type."
        )
        messages = [
            {
                "role": "system",
                "content": NORMALIZER_SYSTEM_PROMPT.format(type_rule=type_rule),
            },
            {"role": "user", "content": content},
        ]
        if previous and issues:
            messages.append({"role": "assistant", "content": previous})
            messages.append(
                {
                    "role": "user",
                    "content": REPAIR_PROMPT.format(
                        types=", ".join(allowed_types) or "the types already listed",
                        issues=json.dumps(list(issues), ensure_ascii=False),
                    ),
                }
            )
        return messages

    async def _post(self, payload: dict) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._client:
            return await self._client.post(
                f"{self._base_url}/chat/completions", json=payload, headers=headers
            )
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            return await client.post(
                f"{self._base_url}/chat/completions", json=payload, headers=headers
            )

    @staticmethod
    def _parse(response: httpx.Response) -> str:
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            document = json.loads(content)["document"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            trace(
                "normalizer.invalid_output",
                **CommitNormalizerProvider._diagnostics(response),
                reason=str(exc),
            )
            raise InvalidProviderOutputError(
                "The commit normalizer did not return a document."
            ) from exc
        if not isinstance(document, str) or not document.strip():
            trace(
                "normalizer.empty_document",
                **CommitNormalizerProvider._diagnostics(response),
            )
            raise InvalidProviderOutputError(
                "The commit normalizer returned an empty document."
            )
        return document.strip()


@Services(AIConfigurationService)
class CommitNormalizerService(Service):
    """Aplica el modelo configurado en Options al documento del commit."""

    AIConfigurationService: AIConfigurationService

    @injectable
    @handle_service_errors
    async def normalize(
        self,
        content: str,
        *,
        previous: str = "",
        issues: Sequence[Mapping[str, str]] = (),
        allowed_types: Sequence[str] = (),
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[CommitNormalization]:
        config, error = await self.AIConfigurationService.get_openrouter_settings(
            db=db
        )
        if error:
            return None, error
        if not config.commit_normalizer_model:
            return CommitNormalization(content=content, model="", applied=False), None

        provider = CommitNormalizerProvider(
            base_url=config.base_url,
            api_key=settings.OPENROUTER_API_KEY,
            model=config.commit_normalizer_model,
        )
        document = await provider.normalize(
            content, previous=previous, issues=issues, allowed_types=allowed_types
        )
        return (
            CommitNormalization(
                content=document,
                model=config.commit_normalizer_model,
                applied=True,
            ),
            None,
        )
