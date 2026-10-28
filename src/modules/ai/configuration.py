"""Editable OpenRouter settings persisted in the shared options table."""

import json
from urllib.parse import urlsplit

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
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
)
from src.modules.options.repository import OptionsRepository
from src.modules.workspaces.embedding.services import EmbeddingService


DEFAULT_OPENROUTER_SETTINGS = {
    "base_url": DEFAULT_OPENROUTER_BASE_URL,
    "classifier_model": None,
    "commit_normalizer_model": None,
    "embedding_model": DEFAULT_OPENROUTER_EMBEDDING_MODEL,
    "embedding_version": DEFAULT_OPENROUTER_EMBEDDING_VERSION,
    "embedding_dimensions": DEFAULT_OPENROUTER_EMBEDDING_DIMENSIONS,
}


class OpenRouterSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    base_url: str = DEFAULT_OPENROUTER_SETTINGS["base_url"]
    classifier_model: str | None = None
    commit_normalizer_model: str | None = None
    embedding_model: str = Field(
        default=DEFAULT_OPENROUTER_SETTINGS["embedding_model"], min_length=1
    )
    embedding_version: str = Field(
        default=DEFAULT_OPENROUTER_SETTINGS["embedding_version"], min_length=1
    )
    embedding_dimensions: int = Field(
        default=DEFAULT_OPENROUTER_EMBEDDING_DIMENSIONS, ge=1, le=65536, strict=True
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
        self, db: AsyncSession = Depends(get_async_db)
    ) -> ServiceResult[OpenRouterSettings]:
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
            return OpenRouterSettings.model_validate(payload), None
        except (TypeError, ValueError) as exc:
            return None, AIConfigurationError(str(exc))

    @injectable
    @handle_service_errors
    async def update_openrouter_settings(
        self,
        payload: dict,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[OpenRouterSettings]:
        current, error = await self.get_openrouter_settings(db=db)
        if error:
            return None, error
        settings = OpenRouterSettings.model_validate(
            {**current.model_dump(), **payload}
        )
        for field, capability in (
            ("classifier_model", "classifier"),
            ("commit_normalizer_model", "commit-normalizer"),
            ("embedding_model", "embedding"),
        ):
            model_id = payload.get(field)
            if model_id and model_id != getattr(current, field):
                catalog, catalog_error = await self.list_models(
                    capability, query=model_id, db=db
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
        return settings, None

    @injectable
    @handle_service_errors
    async def list_models(
        self,
        capability: str,
        query: str = "",
        refresh: bool = False,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult:
        from .catalog import OpenRouterModelCatalog

        config, error = await self.get_openrouter_settings(db=db)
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
