"""Normalización de documentos de commit con el modelo de lenguaje configurado.

El modelo solo reescribe la estructura: produce un documento OKF válido a
partir del texto del chat sin añadir hechos. El backend valida después el
resultado con reglas deterministas, y la resolución de categoría y área
sigue siendo suya.
"""

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

import httpx
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.config.settings import settings
from core.database import get_async_db
from core.lib.base.cache_provider import CacheProvider
from core.lib.debug import emit_test_trace, preview, trace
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
from ..providers.contracts import KnowledgeEvidence
from .mapping import resolve_path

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

#: Instrucción que hace efectiva la ruta guardada en Options. Sin ella el
#: modelo no sabe dónde colocar el documento en su propio JSON.
MAPPING_RULE = (
    " Return exactly one JSON object and nothing else: no code fences and no "
    "commentary. The complete document must be the string value at `{path}`."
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

#: Instrucciones del borrador de perspectiva. Siempre en inglés. Reutiliza el
#: modelo configurado para normalizar, pero redacta una perspectiva del aporte
#: y elige un destino dentro del catálogo ya autorizado por el backend.
PERSPECTIVE_SYSTEM_PROMPT = (
    "You draft one perspective of a knowledge contribution as one OKF Markdown "
    "document. Ground the document only in the supplied contribution, the "
    "authorized evidence and the earlier validated documents of this operation. "
    "You may organize it for the requested perspective, but never add, remove or "
    "invent facts, names, numbers or claims beyond those sources. Put exactly one "
    "`type`, `title` and `description` in the YAML frontmatter between two `---` "
    "delimiter lines. `type` must be one of: {types}. Choose the destination only "
    "from the supplied catalog and return its `category` and `area` exactly as "
    "listed; never invent a destination. Never wrap the document in code fences, "
    "never add commentary, and never claim the document was saved."
)

#: Contrato de salida del borrador de perspectiva.
PERSPECTIVE_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "okf_perspective",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "document": {"type": "string"},
                "document_type": {"type": "string"},
                "category": {"type": "string"},
                "area": {"type": "string"},
            },
            "required": ["document", "document_type", "category", "area"],
        },
    },
}

#: Resolución de un conflicto externo: un único documento completo.
CONFLICT_SYSTEM_PROMPT = (
    "You resolve an edit conflict on one OKF Markdown document. You receive "
    "the base version, the current version and the incoming proposal. Return "
    "one complete document that preserves both valid changes; never invent "
    "facts, names, numbers or claims beyond those three versions. Keep exactly "
    "one `type`, `title` and `description` in the YAML frontmatter between two "
    "`---` delimiter lines. Never wrap the document in code fences, never add "
    "commentary, and never claim the document was saved."
)

CONFLICT_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "okf_conflict_resolution",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"document": {"type": "string"}},
            "required": ["document"],
        },
    },
}


#: Instrucciones del sondeo. Pide JSON sin imponer un esquema: la persona
#: necesita ver la forma real que devuelve el modelo para poder mapearla.
PROBE_SYSTEM_PROMPT = (
    "You receive a short note and return one JSON object that could be saved "
    "as a knowledge document. Choose clear field names and include the whole "
    "document text. Return only the JSON object: no Markdown fences and no "
    "commentary."
)

#: Entrada fija del sondeo, para que la respuesta sea comparable entre modelos.
PROBE_SAMPLE = (
    "Convierte esta nota en un documento: la conciliación de caja compara el "
    "efectivo contado con el registrado al cierre del turno."
)


@dataclass(frozen=True)
class CommitNormalization:
    """Documento listo para validar, con el modelo que lo produjo."""

    content: str
    model: str
    applied: bool


@dataclass(frozen=True)
class CommitPerspectiveDraft:
    """Perspectiva redactada con su destino propuesto dentro del catálogo."""

    content: str
    document_type: str
    category: str
    area: str
    title: str = ""
    model: str = ""


@dataclass(frozen=True)
class CommitNormalizerProbe:
    """Respuesta cruda de un sondeo y su lectura como JSON."""

    content: str
    routed_model: str
    latency_ms: int
    parsed: object | None


@dataclass(frozen=True)
class CommitNormalizerProbeResult:
    """Resultado del sondeo listo para la API de opciones."""

    status: str
    model: str
    routed_model: str
    latency_ms: int
    content: str
    payload: object | None
    message: str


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
        mapping: Mapping[str, str] | None = None,
    ) -> str:
        if not self.available:
            raise ProviderUnavailableError("The commit normalizer is not configured.")

        mapping_path = (mapping or {}).get("document", "")
        messages = self._messages(
            content, previous, issues, allowed_types, mapping_path
        )
        response_format = self._response_format(mapping_path)
        payload = {
            "model": self._model,
            "temperature": 0,
            "messages": messages,
            "response_format": response_format,
        }
        trace(
            "normalizer.request",
            model=self._model,
            repair=bool(previous and issues),
            issue_codes=[issue.get("code", "") for issue in issues],
            allowed_types=list(allowed_types),
            mapping_path=mapping_path,
        )
        emit_test_trace(
            "commit.normalizer.provider_request",
            provider="openrouter",
            model=self._model,
            messages=messages,
            response_format=response_format,
            mapping_path=mapping_path,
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
        document = self._parse(response, mapping)
        emit_test_trace(
            "commit.normalizer.provider_response",
            provider="openrouter",
            model=self._model,
            content=self._raw_content(response),
            document=document,
        )
        return document

    async def draft_perspective(
        self,
        content: str,
        *,
        perspective: str,
        destinations,
        allowed_types: Sequence[str] = (),
        previous: str = "",
        issues: Sequence[str] = (),
        locale: str = "",
        evidence: Sequence[KnowledgeEvidence] = (),
        prior: Sequence[KnowledgeEvidence] = (),
    ) -> CommitPerspectiveDraft:
        """Redacta una perspectiva y elige un destino del catálogo autorizado."""
        if not self.available:
            raise ProviderUnavailableError("The commit normalizer is not configured.")

        payload = {
            "model": self._model,
            "temperature": 0,
            "messages": self._perspective_messages(
                content,
                perspective=perspective,
                destinations=destinations,
                allowed_types=allowed_types,
                previous=previous,
                issues=issues,
                locale=locale,
                evidence=evidence,
                prior=prior,
            ),
            "response_format": PERSPECTIVE_RESPONSE_FORMAT,
        }
        trace(
            "normalizer.perspective.request",
            model=self._model,
            perspective=perspective,
            repair=bool(previous and issues),
            issue_count=len(issues),
            destination_count=len(destinations),
            evidence_count=len(evidence),
            prior_count=len(prior),
        )
        emit_test_trace(
            "commit.specialist.provider_request",
            provider="openrouter",
            model=self._model,
            perspective=perspective,
            messages=payload["messages"],
            response_format=PERSPECTIVE_RESPONSE_FORMAT,
        )
        try:
            response = await self._post(payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "The perspective specialist timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                "The perspective specialist is not reachable."
            ) from exc

        if response.status_code == 429:
            raise RateLimitedError("The perspective specialist reached its rate limit.")
        if response.status_code >= 400:
            raise ProviderUnavailableError(
                "The perspective specialist rejected the request "
                f"({response.status_code})."
            )
        if settings.DEBUG_TRACE:
            trace("normalizer.perspective.response", **self._diagnostics(response))
        draft = replace(self._parse_perspective(response), model=self._model)
        emit_test_trace(
            "commit.specialist.provider_response",
            provider="openrouter",
            model=self._model,
            content=self._raw_content(response),
            document=draft.content,
            document_type=draft.document_type,
            category=draft.category,
            area=draft.area,
        )
        return draft

    async def resolve_conflict(
        self,
        *,
        path: str,
        base: str,
        current: str,
        incoming: str,
    ) -> str:
        """Resuelve un conflicto externo y devuelve el documento completo."""
        if not self.available:
            raise ProviderUnavailableError("The commit normalizer is not configured.")

        payload = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": CONFLICT_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"Path: {path}\n\n"
                        f"Base version:\n{base}\n\n"
                        f"Current version:\n{current}\n\n"
                        f"Incoming proposal:\n{incoming}"
                    ),
                },
            ],
            "response_format": CONFLICT_RESPONSE_FORMAT,
        }
        trace(
            "normalizer.conflict.request",
            model=self._model,
            path=path,
            base_chars=len(base),
            current_chars=len(current),
            incoming_chars=len(incoming),
        )
        try:
            response = await self._post(payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "The conflict resolver timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                "The conflict resolver is not reachable."
            ) from exc

        if response.status_code == 429:
            raise RateLimitedError("The conflict resolver reached its rate limit.")
        if response.status_code >= 400:
            raise ProviderUnavailableError(
                "The conflict resolver rejected the request "
                f"({response.status_code})."
            )
        if settings.DEBUG_TRACE:
            trace("normalizer.conflict.response", **self._diagnostics(response))
        return self._parse_conflict(response)

    async def probe(self, content: str, *, allowed_types: Sequence[str] = ()) -> CommitNormalizerProbe:
        """Pide al modelo un JSON sin imponer el esquema del sistema."""
        if not self.available:
            raise ProviderUnavailableError("The commit normalizer is not configured.")

        payload = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": PROBE_SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ],
        }
        started = time.perf_counter()
        try:
            response = await self._post(payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("The model probe timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError("The model probe is not reachable.") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code == 429:
            raise RateLimitedError("The model probe reached its rate limit.")
        if response.status_code >= 400:
            raise ProviderUnavailableError(
                f"The model probe rejected the request ({response.status_code})."
            )

        body = response.json()
        choice = (body.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        raw = message.get("content")
        content_text = raw if isinstance(raw, str) else ""
        try:
            parsed = json.loads(content_text)
        except (TypeError, ValueError):
            parsed = None
        return CommitNormalizerProbe(
            content=content_text,
            routed_model=body.get("model", ""),
            latency_ms=latency_ms,
            parsed=parsed if isinstance(parsed, (dict, list)) else None,
        )

    @staticmethod
    def _raw_content(response: httpx.Response) -> str:
        """Texto crudo del modelo, solo para la traza autorizada del laboratorio."""
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError):
            return ""
        return content if isinstance(content, str) else ""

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
        mapping_path: str = "",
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
        system = NORMALIZER_SYSTEM_PROMPT.format(type_rule=type_rule)
        if mapping_path and mapping_path != "document":
            system += MAPPING_RULE.format(path=mapping_path)
        messages = [
            {
                "role": "system",
                "content": system,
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

    @staticmethod
    def _perspective_messages(
        content: str,
        *,
        perspective: str,
        destinations,
        allowed_types: Sequence[str],
        previous: str,
        issues: Sequence[str],
        locale: str,
        evidence: Sequence[KnowledgeEvidence] = (),
        prior: Sequence[KnowledgeEvidence] = (),
    ) -> list[dict[str, str]]:
        types = ", ".join(allowed_types) or "the supported OKF types"
        catalog = "\n".join(
            f"- {destination.category}/{destination.area}: "
            f"{destination.description}"
            for destination in destinations
        ) or "- The catalog is empty."
        parts = [
            f"Perspective: {perspective}",
            f"Authorized destination catalog:\n{catalog}",
        ]
        if locale:
            parts.append(f"Write the document body in the language '{locale}'.")
        parts.append(f"Contribution:\n{content}")
        if evidence:
            parts.append(
                "Authorized evidence already in the corpus:\n"
                + "\n\n".join(
                    f"[{item.title}]({item.reference})\n{item.content}"
                    for item in evidence
                )
            )
        if prior:
            parts.append(
                "Earlier validated documents in this operation:\n"
                + "\n\n".join(
                    f"{item.perspective}: [{item.title}]({item.reference or item.path})\n"
                    f"{item.content}"
                    for item in prior
                )
            )
        if previous and issues:
            parts.append(f"Previous draft:\n{previous}")
            parts.append(
                "Correct only these problems and return the whole document "
                "again: " + "; ".join(issues)
            )
        return [
            {
                "role": "system",
                "content": PERSPECTIVE_SYSTEM_PROMPT.format(types=types),
            },
            {"role": "user", "content": "\n\n".join(parts)},
        ]

    @staticmethod
    def _parse_perspective(response: httpx.Response) -> CommitPerspectiveDraft:
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            data = json.loads(content)
            document = data["document"]
            document_type = data["document_type"]
            category = data["category"]
            area = data["area"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            trace(
                "normalizer.perspective.invalid_output",
                **CommitNormalizerProvider._diagnostics(response),
                reason=str(exc),
            )
            raise InvalidProviderOutputError(
                "The perspective specialist did not return a document."
            ) from exc

        fields = (document, document_type, category, area)
        if not isinstance(document, str) or not document.strip():
            raise InvalidProviderOutputError(
                "The perspective specialist returned an empty document."
            )
        if not all(isinstance(value, str) and value.strip() for value in fields[1:]):
            raise InvalidProviderOutputError(
                "The perspective specialist returned an incomplete destination."
            )
        return CommitPerspectiveDraft(
            content=document.strip(),
            document_type=document_type.strip(),
            category=category.strip(),
            area=area.strip(),
        )

    @staticmethod
    def _parse_conflict(response: httpx.Response) -> str:
        """Documento completo de la resolución; nunca un fragmento ni texto."""
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            data = json.loads(content)
            document = data["document"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            trace(
                "normalizer.conflict.invalid_output",
                **CommitNormalizerProvider._diagnostics(response),
                reason=str(exc),
            )
            raise InvalidProviderOutputError(
                "The conflict resolver did not return a document."
            ) from exc
        if not isinstance(document, str) or not document.strip():
            raise InvalidProviderOutputError(
                "The conflict resolver returned an empty document."
            )
        return document

    @staticmethod
    def _response_format(mapping_path: str) -> dict:
        """El esquema fijo solo sirve cuando el mapeo apunta al campo directo.

        Con una ruta propia el modelo necesita libertad para anidar el
        documento; el esquema estricto lo obligaría al campo plano y el mapeo
        guardado nunca resolvería.
        """
        if not mapping_path or mapping_path == "document":
            return NORMALIZER_RESPONSE_FORMAT
        return {"type": "json_object"}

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
    def _parse(
        response: httpx.Response, mapping: Mapping[str, str] | None = None
    ) -> str:
        path = (mapping or {}).get("document", "")
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            model_json = json.loads(content)
            if not isinstance(model_json, (dict, list)):
                raise TypeError("The model answer is not an object.")
            if path:
                document = resolve_path(model_json, path)
                if not (isinstance(document, str) and document.strip()):
                    fallback = (
                        model_json.get("document")
                        if isinstance(model_json, dict)
                        else None
                    )
                    if isinstance(fallback, str) and fallback.strip():
                        trace("normalizer.mapping_fallback", mapping_path=path)
                        document = fallback
            else:
                if not isinstance(model_json, dict):
                    raise TypeError("The model answer is not an object.")
                document = model_json["document"]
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
                mapping_path=path,
                **CommitNormalizerProvider._diagnostics(response),
            )
            raise InvalidProviderOutputError(
                f"The commit normalizer did not return text at `{path}`."
                if path
                else "The commit normalizer returned an empty document."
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
        cache: CacheProvider | None = None,
    ) -> ServiceResult[CommitNormalization]:
        config, error = await self.AIConfigurationService.get_openrouter_settings(
            db=db, cache=cache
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
            content,
            previous=previous,
            issues=issues,
            allowed_types=allowed_types,
            mapping=config.commit_normalizer_mapping,
        )
        return (
            CommitNormalization(
                content=document,
                model=config.commit_normalizer_model,
                applied=True,
            ),
            None,
        )

    @injectable
    @handle_service_errors
    async def perspective_provider(
        self,
        db: AsyncSession = Depends(get_async_db),
        cache: CacheProvider | None = None,
    ) -> ServiceResult[CommitNormalizerProvider]:
        """Resuelve una sola vez el proveedor del borrador de perspectivas.

        La configuración se lee antes del fan-out de especialistas para no
        compartir una ``AsyncSession`` entre llamadas concurrentes.
        """
        config, error = await self.AIConfigurationService.get_openrouter_settings(
            db=db, cache=cache
        )
        if error:
            return None, error
        if not config.commit_normalizer_model:
            return None, ProviderUnavailableError(
                "The commit normalizer is not configured."
            )
        return (
            CommitNormalizerProvider(
                base_url=config.base_url,
                api_key=settings.OPENROUTER_API_KEY,
                model=config.commit_normalizer_model,
            ),
            None,
        )

    @injectable
    @handle_service_errors
    async def draft_perspective(
        self,
        content: str,
        *,
        perspective: str,
        destinations,
        allowed_types: Sequence[str] = (),
        previous: str = "",
        issues: Sequence[str] = (),
        locale: str = "",
        evidence: Sequence[KnowledgeEvidence] = (),
        prior: Sequence[KnowledgeEvidence] = (),
        provider: CommitNormalizerProvider | None = None,
        db: AsyncSession = Depends(get_async_db),
        cache: CacheProvider | None = None,
    ) -> ServiceResult[CommitPerspectiveDraft]:
        """Redacta una perspectiva con el modelo ya configurado para el commit."""
        if provider is None:
            provider, error = await self.perspective_provider(db=db, cache=cache)
            if error:
                return None, error

        draft = await provider.draft_perspective(
            content,
            perspective=perspective,
            destinations=destinations,
            allowed_types=allowed_types,
            previous=previous,
            issues=issues,
            locale=locale,
            evidence=evidence,
            prior=prior,
        )
        return draft, None

    @injectable
    @handle_service_errors
    async def probe(
        self,
        model: str,
        db: AsyncSession = Depends(get_async_db),
        cache: CacheProvider | None = None,
    ) -> ServiceResult[CommitNormalizerProbeResult]:
        """Sondea un modelo y devuelve su JSON sin guardar nada."""
        config, error = await self.AIConfigurationService.get_openrouter_settings(
            db=db, cache=cache
        )
        if error:
            return None, error

        provider = CommitNormalizerProvider(
            base_url=config.base_url,
            api_key=settings.OPENROUTER_API_KEY,
            model=model.strip(),
        )
        if not provider.available:
            return (
                CommitNormalizerProbeResult(
                    status="unavailable",
                    model=model,
                    routed_model="",
                    latency_ms=0,
                    content="",
                    payload=None,
                    message="OpenRouter is not configured on the server.",
                ),
                None,
            )

        try:
            probe = await provider.probe(PROBE_SAMPLE)
        except ProviderTimeoutError:
            status, message = "timeout", "The model did not answer in time."
        except RateLimitedError:
            status, message = "rate_limited", "The model reached its rate limit."
        except ProviderUnavailableError:
            status, message = "unavailable", "The model is not reachable."
        else:
            if probe.parsed is not None:
                status, message = "json", ""
            else:
                status, message = "not_json", "The model answer is not JSON."
            return (
                CommitNormalizerProbeResult(
                    status=status,
                    model=model,
                    routed_model=probe.routed_model,
                    latency_ms=probe.latency_ms,
                    content=probe.content,
                    payload=probe.parsed,
                    message=message,
                ),
                None,
            )

        return (
            CommitNormalizerProbeResult(
                status=status,
                model=model,
                routed_model="",
                latency_ms=0,
                content="",
                payload=None,
                message=message,
            ),
            None,
        )
