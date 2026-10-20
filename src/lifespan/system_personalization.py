"""Lifespan wiring for request-scoped system personalization settings."""

from fastapi import FastAPI, Request
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from core.lib.hooks.lifespan import on_app_init


class SystemPersonalizationMiddleware(BaseHTTPMiddleware):
    """Load the active system appearance into each rendered request."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if not request.url.path.startswith(("/api/", "/app-static/", "/media/")):
            from core.lib.register.container import resolve
            from src.domain.services.system_personalization import (
                DEFAULT_PERSONALIZATION,
                SystemPersonalizationService,
            )

            request.state.personalization = dict(DEFAULT_PERSONALIZATION)
            try:
                config, error = await resolve(
                    SystemPersonalizationService
                ).get_settings()
                if not error and config:
                    request.state.personalization.update(config)
            except Exception:
                pass
        return await call_next(request)


@on_app_init
def install_system_personalization_middleware(app: FastAPI) -> None:
    """Install middleware before serving requests and rebuild Starlette's stack."""
    if any(
        getattr(middleware, "cls", None) is SystemPersonalizationMiddleware
        for middleware in app.user_middleware
    ):
        return

    app.user_middleware.insert(0, Middleware(SystemPersonalizationMiddleware))
    app.middleware_stack = None


def personalization_context_processor(request: Request) -> dict[str, object]:
    """Expose the request's active personalization to Jinja templates."""
    return {"personalization": getattr(request.state, "personalization", {})}
