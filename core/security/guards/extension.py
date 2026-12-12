from core.lib.register.extension import Extension
from fastapi import FastAPI
from guard.middleware import SecurityMiddleware


class AppSecurityMiddleware(SecurityMiddleware):
    """Resolve endpoint-specific Guard settings for the OAuth authorize route."""

    def _populate_guard_state(self, guard_request, request) -> None:
        super()._populate_guard_state(guard_request, request)
        if request.url.path == "/api/v1/auth/authorize":
            guard_request.state.guard_route_id = (
                "src.api.auth.controller.AuthController.authorize_client"
            )
        elif request.url.path == "/api/v1/auth/authorize/decision":
            guard_request.state.guard_route_id = (
                "src.api.auth.controller.AuthController.decide_oauth_authorization"
            )
        elif request.url.path == "/api/v1/auth/token":
            guard_request.state.guard_route_id = (
                "src.api.auth.controller.AuthController.token"
            )
        elif request.url.path == "/api/v1/options/ai/openrouter":
            guard_request.state.guard_route_id = (
                "src.api.options.controller.OptionsController.update_openrouter_settings"
            )


class FastAPI_Guard(Extension):
    def __init__(self, app: FastAPI):
        self.app = app

    def extends(self):
        from . import guard
        from .settings import config

        self.app.state.guard_decorator = guard
        self.app.add_middleware(AppSecurityMiddleware, config=config)
