"""Editable OpenRouter settings persisted in the shared options table."""

import json
from urllib.parse import urlsplit

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.base.cache_provider import CacheProvider
from core.lib.decorators.exceptions import BaseError, ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service
from .constants import (
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_OPENROUTER_EMBEDDING_DIMENSIONS,
    DEFAULT_OPENROUTER_EMBEDDING_MODEL,
    DEFAULT_OPENROUTER_EMBEDDING_VERSION,
    DEFAULT_OPENROUTER_FIND_BUDGET,
    DEFAULT_OPENROUTER_SEARCH_BUDGET,
    DEFAULT_OPENROUTER_SEARCH_ONE_BUDGET,
    DEFAULT_OPENROUTER_SYNTHESIS_BUDGET,
)
from .catalog import ModelCapability
from .normalizer.mapping import MappingError, SYSTEM_MAPPING_FIELDS, validate_path
from src.modules.options.repository import OptionsRepository
from src.modules.workspaces.embedding.services import EmbeddingService


DEFAULT_OPENROUTER_SETTINGS = {
    "base_url": DEFAULT_OPENROUTER_BASE_URL,
    "classifier_model": None,
    "commit_normalizer_model": None,
    "commit_normalizer_mapping": {},
    "embedding_model": DEFAULT_OPENROUTER_EMBEDDING_MODEL,
    "embedding_version": DEFAULT_OPENROUTER_EMBEDDING_VERSION,
    "embedding_dimensions": DEFAULT_OPENROUTER_EMBEDDING_DIMENSIONS,
    "find_budget": DEFAULT_OPENROUTER_FIND_BUDGET,
    "search_budget": DEFAULT_OPENROUTER_SEARCH_BUDGET,
    "search_one_budget": DEFAULT_OPENROUTER_SEARCH_ONE_BUDGET,
    "synthesis_budget": DEFAULT_OPENROUTER_SYNTHESIS_BUDGET,
}

#: La configuración se cachea entera para que el mapeo no se lea de la base
#: en cada normalización. Se invalida al guardar opciones.
OPENROUTER_SETTINGS_CACHE_KEY = "ai:openrouter:settings"
OPENROUTER_SETTINGS_CACHE_TTL = 300


class OpenRouterSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    base_url: str = DEFAULT_OPENROUTER_SETTINGS["base_url"]
    classifier_model: str | None = None
    commit_normalizer_model: str | None = None
    commit_normalizer_mapping: dict[str, str] = Field(default_factory=dict)
    embedding_model: str = Field(
        default=DEFAULT_OPENROUTER_SETTINGS["embedding_model"], min_length=1
    )
    embedding_version: str = Field(
        default=DEFAULT_OPENROUTER_SETTINGS["embedding_version"], min_length=1
    )
    embedding_dimensions: int = Field(
        default=DEFAULT_OPENROUTER_EMBEDDING_DIMENSIONS, ge=1, le=65536, strict=True
    )
    find_budget: int = Field(
        default=DEFAULT_OPENROUTER_FIND_BUDGET, ge=0, strict=True
    )
    search_budget: int = Field(
        default=DEFAULT_OPENROUTER_SEARCH_BUDGET, ge=0, strict=True
    )
    search_one_budget: int = Field(
        default=DEFAULT_OPENROUTER_SEARCH_ONE_BUDGET, ge=0, strict=True
    )
    synthesis_budget: int = Field(
        default=DEFAULT_OPENROUTER_SYNTHESIS_BUDGET, ge=0, strict=True
    )

    @field_validator(
        "classifier_model",
        "commit_normalizer_model",
        "embedding_model",
        "embedding_version",
    )
    @classmethod
    def validate_model_names(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("model identifiers and versions cannot be empty")
        return value

    @field_validator("commit_normalizer_mapping")
    @classmethod
    def validate_mapping(cls, value: dict[str, str]) -> dict[str, str]:
        normalized: dict[str, str] = {}
        for field, path in value.items():
            if field not in SYSTEM_MAPPING_FIELDS:
                raise ValueError(f"unknown system field: {field}")
            try:
                normalized[field] = validate_path(path)
            except MappingError as exc:
                raise ValueError(str(exc)) from exc
        return normalized

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        parsed = urlsplit(value.rstrip("/"))
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.hostname is None
            or not (
                parsed.hostname == "openrouter.ai"
                or parsed.hostname.endswith(".openrouter.ai")
            )
            or parsed.path != "/api/v1"
            or parsed.port not in (None, 443)
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path.endswith(("/chat/completions", "/embeddings", "/models"))
        ):
            raise ValueError("base_url must be an HTTPS API root, not an operation endpoint")
        return value.rstrip("/")


class AIConfigurationError(BaseError):
    message = "The saved OpenRouter configuration is invalid."
    code = "AI_CONFIGURATION_INVALID"
    status_code = 400


async def _cache_get(cache: CacheProvider | None, key: str):
    if cache is None:
        return None
    try:
        return await cache.get(key)
    except Exception:
        return None


async def _cache_set(cache: CacheProvider | None, key: str, value, ttl: int) -> None:
    if cache is None:
        return
    try:
        await cache.set(key, value, ttl)
    except Exception:
        return


async def _cache_delete(cache: CacheProvider | None, key: str) -> None:
    if cache is None:
        return
    try:
        await cache.delete(key)
    except Exception:
        return


@Repositories(OptionsRepository)
@Services(EmbeddingService)
class AIConfigurationService(Service):
    OptionsRepository: OptionsRepository
    EmbeddingService: EmbeddingService

    def __init__(self) -> None:
        self._catalog = None
        self._catalog_base_url = ""

    @injectable
    @handle_service_errors
    async def get_openrouter_settings(
        self,
        db: AsyncSession = Depends(get_async_db),
        cache: CacheProvider | None = None,
    ) -> ServiceResult[OpenRouterSettings]:
        cached = await _cache_get(cache, OPENROUTER_SETTINGS_CACHE_KEY)
        # Una entrada escrita por una versión anterior puede no traer todos los
        # campos: Pydantic los completaría con su default y devolvería null
        # (por ejemplo, classifier_model) sin consultar la fila persistida.
        if isinstance(cached, dict) and all(
            field in cached for field in OpenRouterSettings.model_fields
        ):
            try:
                return OpenRouterSettings.model_validate(cached), None
            except ValueError:
                pass

        option = await self.OptionsRepository.get_or_create(
            name="openrouter",
            context="ai",
            value=json.dumps(DEFAULT_OPENROUTER_SETTINGS, separators=(",", ":")),
            db=db,
        )
        try:
            payload = json.loads(option.value)
            if not isinstance(payload, dict):
                raise ValueError("configuration must be a JSON object")
            settings = OpenRouterSettings.model_validate(payload)
        except (TypeError, ValueError) as exc:
            return None, AIConfigurationError(str(exc))
        await _cache_set(
            cache,
            OPENROUTER_SETTINGS_CACHE_KEY,
            settings.model_dump(),
            OPENROUTER_SETTINGS_CACHE_TTL,
        )
        return settings, None

    @injectable
    @handle_service_errors
    async def update_openrouter_settings(
        self,
        payload: dict,
        db: AsyncSession = Depends(get_async_db),
        cache: CacheProvider | None = None,
    ) -> ServiceResult[OpenRouterSettings]:
        updates = dict(payload)
        clear_classifier_model = updates.pop("clear_classifier_model", False)
        classifier_model = updates.get("classifier_model")
        if clear_classifier_model and classifier_model is not None:
            return None, AIConfigurationError(
                "Cannot select and clear the classifier in one update."
            )
        if classifier_model is None:
            updates.pop("classifier_model", None)
        if clear_classifier_model:
            updates["classifier_model"] = None

        # La escritura se fusiona con lo persistido, nunca con una instantánea
        # de caché: una entrada vieja no debe reescribir campos que la petición
        # no incluyó (por ejemplo, borrar el clasificador al guardar el mapeo).
        current, error = await self.get_openrouter_settings(db=db, cache=None)
        if error:
            return None, error
        try:
            settings = OpenRouterSettings.model_validate(
                {**current.model_dump(), **updates}
            )
        except ValidationError as exc:
            return None, AIConfigurationError(str(exc))
        for field, capability in (
            ("classifier_model", "classifier"),
            ("commit_normalizer_model", "commit-normalizer"),
            ("embedding_model", "embedding"),
        ):
            model_id = updates.get(field)
            if model_id and model_id != getattr(current, field):
                catalog, catalog_error = await self.list_models(
                    capability, query=model_id, db=db, cache=cache
                )
                if catalog_error:
                    return None, catalog_error
                if not any(model.id == model_id for model in catalog.data):
                    return None, AIConfigurationError(
                        f"The selected {field.replace('_', ' ')} is not compatible."
                    )
        embedding_identity = (
            "embedding_model",
            "embedding_version",
            "embedding_dimensions",
        )
        if any(
            getattr(settings, field) != getattr(current, field)
            for field in embedding_identity
        ):
            _changed, stale_error = await self.EmbeddingService.mark_all_stale(db=db)
            if stale_error:
                return None, stale_error
        option = await self.OptionsRepository.get_by_context_and_name(
            "ai", "openrouter", db=db
        )
        serialized = json.dumps(settings.model_dump(), separators=(",", ":"))
        if option:
            await self.OptionsRepository.update_option(
                option.id, "openrouter", "ai", serialized, db=db
            )
        else:
            await self.OptionsRepository.create(
                "openrouter", "ai", serialized, db=db
            )
        await _cache_delete(cache, OPENROUTER_SETTINGS_CACHE_KEY)
        return settings, None

    @injectable
    @handle_service_errors
    async def list_models(
        self,
        capability: ModelCapability,
        query: str = "",
        refresh: bool = False,
        db: AsyncSession = Depends(get_async_db),
        cache: CacheProvider | None = None,
    ) -> ServiceResult:
        from .catalog import OpenRouterModelCatalog

        config, error = await self.get_openrouter_settings(db=db, cache=cache)
        if error:
            return None, error
        if self._catalog is None or self._catalog_base_url != config.base_url:
            self._catalog = OpenRouterModelCatalog(base_url=config.base_url)
            self._catalog_base_url = config.base_url
        result = await self._catalog.list_models(
            capability, query=query, refresh=refresh
        )
        if result.error:
            return None, AIConfigurationError(result.error)
        return result, None
