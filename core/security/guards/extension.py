from core.lib.register.extension import Extension
from fastapi import FastAPI
from guard.middleware import SecurityMiddleware
from core.lib.http.logging import install_request_log_filters


class AppSecurityMiddleware(SecurityMiddleware):
    """Resolve endpoint-specific Guard settings before FastAPI routes requests."""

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
        elif request.method == "GET" and request.url.path in {"/sign/in", "/sign/in/"}:
            guard_request.state.guard_route_id = (
                "src.app.templates.sign.template.SignTemplate.sign_in"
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

        install_request_log_filters()
        self.app.state.guard_decorator = guard
        self.app.add_middleware(AppSecurityMiddleware, config=config)
