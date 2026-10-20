from fastapi import Request, Response
from fastapi.responses import JSONResponse

from core.config.settings import settings
from core.lib.decorators import Get, Post
from core.lib.decorators.services import Services
from core.lib.register import Controller

from src.modules.auth.services import AuthService


@Services(AuthService)
class AuthController(Controller):
    """Gestión de sesión y tokens API."""

    # Este controller no tiene permisos Shield: /auth/refresh es un
    # endpoint público que se llama precisamente cuando el JWT expiró.
    __shield_open__ = True

    AuthService: AuthService

    @Post("/refresh")
    async def refresh_token(self, request: Request, response: Response) -> JSONResponse:
        refresh_token = request.cookies.get("refresh_token")

        if not refresh_token:
            return JSONResponse(status_code=401, content={"detail": "Refresh token missing"})

        # 1. Delegar toda la lógica de negocio al Service
        tokens, error = self.AuthService.refresh_tokens(refresh_token)

        if error or not tokens:
            # Si el refresh expiró o es inválido, borramos las cookies
            resp = JSONResponse(status_code=401, content={"detail": "Invalid or expired refresh token"})
            resp.delete_cookie("access_token")
            resp.delete_cookie("refresh_token", path="/")
            return resp

        new_access_token, new_refresh_token = tokens

        # 2. Retornar con las nuevas cookies
        resp = JSONResponse(status_code=200, content={"success": True})
        
        is_secure = settings.COOKIE_SECURE
        
        resp.set_cookie(
            key="access_token",
            value=new_access_token,
            httponly=True,
            secure=is_secure,
            samesite="lax",
        )
        
        resp.set_cookie(
            key="refresh_token",
            value=new_refresh_token,
            httponly=True,
            secure=is_secure,
            samesite="lax",
            path="/",
        )
        
        return resp

    @Get("/session")
    async def session_info(self, request: Request) -> JSONResponse:
        """Información temporal de la sesión abierta (claims + TTLs del JWT).

        Público como /refresh: consulta la propia sesión del cookie. Nunca
        expone el token — solo identidad, issued_at/expires_at y TTL restante.
        El heartbeat del frontend lo usa para programar el refresh.
        """
        access_token = request.cookies.get("access_token")
        has_refresh_cookie = request.cookies.get("refresh_token") is not None

        info, error = self.AuthService.session_info(
            access_token=access_token, has_refresh_cookie=has_refresh_cookie
        )

        if error or not info:
            return JSONResponse(status_code=401, content={"detail": "No hay sesión activa"})

        return JSONResponse(status_code=200, content=info.model_dump(mode="json"))
