import secrets
from typing import Optional

from core.lib.decorators import Delete, Get, Post, Put
from core.lib.decorators.exceptions import SystemError
from core.lib.register import Controller
from core.security.shield import Shield
from core.config.settings import settings
from core.lib.decorators.services import Services
from core.lib.http.errors import api_error, correlation_id
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from core.security.guards import guard
from core.security.csrf.csrf import CSRF

from src.modules.options.services import OptionsService
from src.modules.options.schemas import CreateOption
from src.modules.options.schemas import Option
from src.modules.ai.configuration import AIConfigurationService
from src.modules.ai.catalog import ModelCapability
from src.modules.ai.normalizer.services import CommitNormalizerService
from src.api.options.types import (
    ModelCatalogResponse,
    OpenRouterProbeRequest,
    OpenRouterProbeResponse,
    OpenRouterSettingsResponse,
    OpenRouterSettingsUpdate,
    OAuthClientProfileCreate,
    OAuthClientProfileDeleteResponse,
    OAuthClientProfileUpdate,
)
from src.modules.auth.confidential_clients.services import (
    ConfidentialOAuthClientService,
)
from src.modules.auth.confidential_clients.schemas import (
    CreatedOAuthClientProfile,
    OAuthClientProfile,
)


@Shield.register(context="Options API")
@Services(
    OptionsService,
    AIConfigurationService,
    CommitNormalizerService,
    ConfidentialOAuthClientService,
)
class OptionsController(Controller):
    OptionsService: OptionsService
    AIConfigurationService: AIConfigurationService
    CommitNormalizerService: CommitNormalizerService
    ConfidentialOAuthClientService: ConfidentialOAuthClientService

    @staticmethod
    def _cache(request: Request):
        """Caché opcional: la configuración funciona sin driver."""
        return getattr(request.app.state, "CACHE", None)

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
    ) -> OpenRouterSettingsResponse | JSONResponse:
        result, error = await self.AIConfigurationService.get_openrouter_settings(
            cache=self._cache(request)
        )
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
            payload.model_dump(exclude_unset=True), cache=self._cache(request)
        )
        if error:
            return api_error(error, correlation_id(request))
        return OpenRouterSettingsResponse(**result.model_dump())

    @Get("/oauth/clients", response_model=None)
    @Shield.need(
        name="options.oauth.read",
        action="read",
        type="endpoint",
        description="List confidential OAuth clients without returning their secrets.",
    )
    async def list_oauth_client_profiles(
        self, request: Request
    ) -> list[OAuthClientProfile] | JSONResponse:
        result, error = await self.ConfidentialOAuthClientService.list_profiles()
        if error:
            return api_error(error, correlation_id(request))
        if result is None:
            return api_error(SystemError(), correlation_id(request))
        return result

    @guard.suspicious_detection(enabled=False)
    @Post("/oauth/clients", response_model=None)
    @Shield.need(
        name="options.oauth.update",
        action="create",
        type="endpoint",
        description="Create a confidential OAuth client and return its secret once.",
    )
    @CSRF(sources=["header"])
    async def create_oauth_client_profile(
        self,
        request: Request,
        response: Response,
        payload: OAuthClientProfileCreate,
    ) -> CreatedOAuthClientProfile | JSONResponse:
        expected_csrf = getattr(request.state, "csrf_token", "")
        provided_csrf = request.headers.get("x-csrf-token", "")
        if not expected_csrf or not secrets.compare_digest(provided_csrf, expected_csrf):
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "CSRF_FAILED", "message": "CSRF validation failed."}},
            )
        result, error = await self.ConfidentialOAuthClientService.create_profile(
            payload.provider,
            payload.name,
            payload.redirect_uris,
            payload.token_endpoint_auth_method,
        )
        if error:
            return api_error(error, correlation_id(request))
        if result is None:
            return api_error(SystemError(), correlation_id(request))
        response.headers["Cache-Control"] = "no-store"
        return result

    @guard.suspicious_detection(enabled=False)
    @Put("/oauth/clients/{client_id}", response_model=None)
    @Shield.need(
        name="options.oauth.update",
        action="update",
        type="endpoint",
        description="Update an OAuth client profile without exposing its secret.",
    )
    @CSRF(sources=["header"])
    async def update_oauth_client_profile(
        self, request: Request, client_id: str, payload: OAuthClientProfileUpdate
    ) -> OAuthClientProfile | JSONResponse:
        expected_csrf = getattr(request.state, "csrf_token", "")
        provided_csrf = request.headers.get("x-csrf-token", "")
        if not expected_csrf or not secrets.compare_digest(provided_csrf, expected_csrf):
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "CSRF_FAILED", "message": "CSRF validation failed."}},
            )
        result, error = await self.ConfidentialOAuthClientService.update_profile(
            client_id,
            payload.name,
            payload.redirect_uris,
            payload.token_endpoint_auth_method,
        )
        if error:
            return api_error(error, correlation_id(request))
        if result is None:
            return api_error(SystemError(), correlation_id(request))
        return result

    @guard.suspicious_detection(enabled=False)
    @Delete("/oauth/clients/{client_id}", response_model=None)
    @Shield.need(
        name="options.oauth.update",
        action="delete",
        type="endpoint",
        description="Delete a confidential OAuth client profile.",
    )
    @CSRF(sources=["header"])
    async def delete_oauth_client_profile(
        self, request: Request, client_id: str
    ) -> OAuthClientProfileDeleteResponse | JSONResponse:
        expected_csrf = getattr(request.state, "csrf_token", "")
        provided_csrf = request.headers.get("x-csrf-token", "")
        if not expected_csrf or not secrets.compare_digest(provided_csrf, expected_csrf):
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "CSRF_FAILED", "message": "CSRF validation failed."}},
            )
        result, error = await self.ConfidentialOAuthClientService.delete_profile(
            client_id
        )
        if error:
            return api_error(error, correlation_id(request))
        if result is None:
            return api_error(SystemError(), correlation_id(request))
        return OAuthClientProfileDeleteResponse(deleted=result)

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
    ) -> ModelCatalogResponse | JSONResponse:
        result, error = await self.AIConfigurationService.list_models(
            capability, query=q, cache=self._cache(request)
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
    ) -> ModelCatalogResponse | JSONResponse:
        result, error = await self.AIConfigurationService.list_models(
            capability, query=q, refresh=True, cache=self._cache(request)
        )
        if error:
            return api_error(error, correlation_id(request))
        return ModelCatalogResponse(**result.model_dump())

    @Post("/ai/openrouter/probe", response_model=None)
    @guard.rate_limit(
        requests=settings.RATE_LIMIT_LLM_REQUESTS,
        window=settings.RATE_LIMIT_LLM_WINDOW,
    )
    @Shield.need(
        name="options.ai.probe", action="execute", type="endpoint",
        description="Send a fixed sample to an OpenRouter model and return its JSON answer.",
    )
    async def probe_openrouter_model(
        self,
        request: Request,
        payload: OpenRouterProbeRequest,
    ) -> OpenRouterProbeResponse | JSONResponse:
        result, error = await self.CommitNormalizerService.probe(
            payload.model, cache=self._cache(request)
        )
        if error:
            return api_error(error, correlation_id(request))
        return OpenRouterProbeResponse(
            status=result.status,
            model=result.model,
            routed_model=result.routed_model,
            latency_ms=result.latency_ms,
            content=result.content,
            payload=result.payload,
            message=result.message,
        )
