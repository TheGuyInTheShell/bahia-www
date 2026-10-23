from core.lib.decorators import Post, Get, Services
from core.lib.register import Partial
from core.config.settings import settings
from core.lib.source import Source, Apis

from src.modules.auth.services import AuthService
from src.modules.users.services import UsersService
from sqlalchemy.ext.asyncio import AsyncSession
from core.database import get_async_db
from fastapi import Depends, Form as FastAPIForm, Request
from fastapi.responses import HTMLResponse
from fastcore.xml import Div, to_xml
from typing import Annotated
from core.security.csrf.csrf import CSRF
from core.lib.i18n.dependencies import get_translator
from src.app.partials.sign.continuation import safe_local_continuation

@Source.apis
@Services(AuthService, UsersService)
class SignPartial(Partial):

    Apis: Apis


    AuthService: "AuthService"
    # UserService: "UsersService"

    @Post("/in", response_class=HTMLResponse)
    @CSRF(["form"])
    async def sign_in_partial(
        self,
        request: Request,
        username: Annotated[str, FastAPIForm()],
        password: Annotated[str, FastAPIForm()],
        next: Annotated[str | None, FastAPIForm()] = None,
    ) -> HTMLResponse:

        translator = get_translator(request)
        user, error = await self.AuthService.authenticate_user(username, password)

        if error or user is None:
            content = to_xml(
                Div(
                    translator("htmx.sign_in.invalid_credentials", "Incorrect username or password", area="htmx"),
                    role="alert",
                    cls="alert alert-error text-white text-sm font-semibold rounded-lg shadow-md p-3 animate-pulse flex items-center justify-center w-full",
                )
            )
            # Retornamos 200 para que HTMX pueda procesar el swap (ya que ignora los 401 por defecto)
            return HTMLResponse(content=content, status_code=200)

        access_token, error = self.AuthService.create_token(
            data={
                "sub": user.username,
                "email": user.email,
                "role": user.role,
                "full_name": user.full_name,
                "id": user.id,
            }
        )
        if error or not access_token:
            return HTMLResponse(content=translator("htmx.sign_in.token_error", "Error creating access token", area="htmx"), status_code=500)

        refresh_token, error = self.AuthService.create_refresh_token(
            data={
                "sub": user.username,
                "email": user.email,
                "role": user.role,
                "full_name": user.full_name,
                "id": user.id,
            }
        )
        if error or not refresh_token:
            return HTMLResponse(content=translator("htmx.sign_in.refresh_token_error", "Error creating refresh token", area="htmx"), status_code=500)

        content = to_xml(
            Div(
                translator("htmx.sign_in.success", "Login successful! Redirecting...", area="htmx"),
                role="alert",
                cls="success-msg alert alert-success text-white text-sm font-semibold rounded-lg shadow-md p-3 animate-bounce flex items-center justify-center w-full",
            )
        )

        response = HTMLResponse(content=content, status_code=200)

        is_secure = settings.COOKIE_SECURE
        response.set_cookie(
            key="access_token",
            value=access_token,
            httponly=True,
            secure=is_secure,
            samesite="lax",
        )
        response.set_cookie(
            key="refresh_token",
            value=refresh_token,
            httponly=True,
            secure=is_secure,
            samesite="lax",
            # path="/" (antes {prefix}/auth/refresh): el cookie debe viajar
            # también en navegaciones de página para que el SessionRefresh
            # addon pueda recuperar la sesión cuando el access token expiró.
            path="/",
        )

        continuation = safe_local_continuation(next)
        response.headers["Location"] = continuation
        response.headers["HX-Redirect"] = continuation
        return response

    @Get("/out", response_class=HTMLResponse)
    def sign_out_partial(self) -> HTMLResponse:

        response = HTMLResponse(content="", status_code=303)
        response.delete_cookie("access_token")
        response.delete_cookie("refresh_token", path="/")
        response.headers["Location"] = "/sign/in/"
        return response
