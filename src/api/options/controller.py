import secrets
from typing import Optional

from core.lib.decorators import Get, Post, Put
from core.lib.register import Controller
from core.security.shield import Shield
from core.lib.decorators.services import Services
from core.lib.http.errors import error_response
from fastapi import Request
from fastapi.responses import JSONResponse
from core.security.guards import guard
from core.security.csrf.csrf import CSRF

from src.modules.options.services import OptionsService
from src.modules.options.schemas import CreateOption
from src.modules.options.schemas import Option
from src.modules.ai.configuration import AIConfigurationService
from src.modules.ai.catalog import ModelCapability
from src.api.options.types import (
    ModelCatalogResponse,
    OpenRouterSettingsResponse,
    OpenRouterSettingsUpdate,
)
from src.api.utils.auth import correlation_id
from src.api.utils.errors import api_error


@Shield.register(context="Options API")
@Services(OptionsService, AIConfigurationService)
class OptionsController(Controller):
    OptionsService: OptionsService
    AIConfigurationService: AIConfigurationService

    @Get("/")
    @Shield.need(
        name="read.option",
        action="read",
        type="endpoint",
        description="Fetch options by context, commonly used to read a platform-wide setting.",
    )
    async def get_options(self, context: Optional[str] = None) -> list[Option]:
        return await self.OptionsService.list_options(context)

    @Post("/")
    @Shield.need(
        name="create.option",
        action="create",
        type="endpoint",
        description="Store a new platform option (e.g., a default workspace visibility)",
    )
    async def create_option(
        self, payload: CreateOption
    ):
        return await self.OptionsService.create_options(
            payload.name, payload.context, payload.value
        )

    @Put("/id/{id}")
    @Shield.need(
        name="update.option",
        action="update",
        type="endpoint",
        description="Update an existing platform option",
    )
    async def update_option(self, id: str, payload: CreateOption) -> Option:
        result = await self.OptionsService.update_option(
            int(id), payload.name, payload.context, payload.value
        )
        if result is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Option not found")
        return result

    @Get("/ai/openrouter", response_model=None)
    @Shield.need(
        name="options.ai.read", action="read", type="endpoint",
        description="Read non-secret OpenRouter model settings.",
    )
    async def get_openrouter_settings(
        self, request: Request
    ) -> OpenRouterSettingsResponse:
        result, error = await self.AIConfigurationService.get_openrouter_settings()
        if error:
            return api_error(error, correlation_id(request))
        return OpenRouterSettingsResponse(**result.model_dump())

    @guard.suspicious_detection(enabled=False)
    @Put("/ai/openrouter", response_model=None)
    @Shield.need(
        name="options.ai.update", action="update", type="endpoint",
        description="Update non-secret OpenRouter model settings.",
    )
    @CSRF(sources=["header"])
    async def update_openrouter_settings(
        self, request: Request, payload: OpenRouterSettingsUpdate
    ) -> OpenRouterSettingsResponse | JSONResponse:
        expected_csrf = getattr(request.state, "csrf_token", "")
        provided_csrf = request.headers.get("x-csrf-token", "")
        if not expected_csrf or not secrets.compare_digest(provided_csrf, expected_csrf):
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "CSRF_FAILED", "message": "CSRF validation failed."}},
            )
        result, error = await self.AIConfigurationService.update_openrouter_settings(
            payload.model_dump(exclude_unset=True)
        )
        if error:
            return api_error(error, correlation_id(request))
        return OpenRouterSettingsResponse(**result.model_dump())

    @Get("/ai/models", response_model=None)
    @Shield.need(
        name="options.ai.read", action="read", type="endpoint",
        description="Search OpenRouter models by supported capability.",
    )
    async def list_openrouter_models(
        self,
        request: Request,
        capability: ModelCapability,
        q: str = "",
    ) -> ModelCatalogResponse:
        result, error = await self.AIConfigurationService.list_models(
            capability, query=q
        )
        if error:
            return api_error(error, correlation_id(request))
        return ModelCatalogResponse(**result.model_dump())

    @Post("/ai/models/refresh", response_model=None)
    @Shield.need(
        name="options.ai.refresh", action="update", type="endpoint",
        description="Refresh the cached OpenRouter model catalog.",
    )
    async def refresh_openrouter_models(
        self,
        request: Request,
        capability: ModelCapability,
        q: str = "",
    ) -> ModelCatalogResponse:
        result, error = await self.AIConfigurationService.list_models(
            capability, query=q, refresh=True
        )
        if error:
            return api_error(error, correlation_id(request))
        return ModelCatalogResponse(**result.model_dump())
