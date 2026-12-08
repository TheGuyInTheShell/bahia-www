import re
import secrets
from typing import Literal, cast
from urllib.parse import urlencode

from fastapi import Form, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from core.config.settings import settings
from core.lib.decorators import Get, Post
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.guards import guard

from src.modules.auth.services import AuthService
from src.modules.auth.client_grants.services import ClientGrantService
from src.modules.auth.client_sessions.services import (
    ClientSessionService,
    WEB_CLIENT_ID,
)
from src.api.auth.types import (
    DeviceCodeRequest,
    DeviceDecisionRequest,
    TokenResponse,
)

_OPENCODE_REDIRECT_PATHS = {"/callback", "/mcp/oauth/callback"}
_PKCE_S256_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")


@Services(AuthService, ClientGrantService, ClientSessionService)
class AuthController(Controller):
    """Gestión de sesión y tokens API."""

    # Este controller no tiene permisos Shield: /auth/refresh es un
    # endpoint público que se llama precisamente cuando el JWT expiró.
    __shield_open__ = True

    AuthService: AuthService
    ClientGrantService: ClientGrantService
    ClientSessionService: ClientSessionService

    async def _current_user_id(self, request: Request) -> int | None:
        token = request.cookies.get("access_token")
        if not token:
            return None
        payload, error = self.AuthService.decode_token(token)
        if error or not payload or getattr(payload, "type", "") != "access":
            return None
        if not await self.ClientSessionService.is_active(
            getattr(payload, "sid", None)
        ):
            return None
        user, error = await self.AuthService.get_current_user(token=token)
        if error or not user:
            return None
        return user.id

    @Post("/device/code")
    async def create_device_code(self, data: DeviceCodeRequest) -> JSONResponse:
        allowed = {
            client_id.strip()
            for client_id in settings.AUTH_DEVICE_CLIENT_IDS.split(",")
            if client_id.strip()
        }
        if data.client_id not in allowed:
            return JSONResponse(status_code=400, content={"error": "invalid_client"})
        response = await self.ClientGrantService.create_device_authorization(data.client_id)
        return JSONResponse(status_code=200, content=response.model_dump(mode="json"))

    @Get("/device/verify", response_class=HTMLResponse)
    async def device_verification_page(self, request: Request) -> Response:
        user_id = await self._current_user_id(request)
        if user_id is None:
            continuation = request.url.path
            if request.url.query:
                continuation += f"?{request.url.query}"
            return RedirectResponse(
                f"/sign/in?{urlencode({'next': continuation})}",
                status_code=302,
            )
        user_code = request.query_params.get("user_code", "")
        escaped_code = user_code.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
        return HTMLResponse(
            '<main><h1>Autorizar cliente</h1>'
            '<form method="post" action="/api/v1/auth/device/verify">'
            f'<input type="hidden" name="csrf_token" value="{request.state.csrf_token}">'
            f'<label>Código <input name="user_code" value="{escaped_code}" maxlength="8" required></label>'
            '<button name="decision" value="approve">Autorizar</button>'
            '<button name="decision" value="deny">Denegar</button></form></main>'
        )

    @Post("/device/verify")
    async def decide_device(
        self,
        request: Request,
        user_code: str = Form(...),
        decision: str = Form(...),
        csrf_token: str | None = Form(None),
    ) -> JSONResponse:
        expected_csrf = getattr(request.state, "csrf_token", "")
        if not csrf_token or not secrets.compare_digest(csrf_token, expected_csrf):
            return JSONResponse(status_code=403, content={"error": "csrf_failed"})
        user_id = await self._current_user_id(request)
        if user_id is None:
            return JSONResponse(status_code=401, content={"error": "login_required"})
        if decision not in ("approve", "deny"):
            return JSONResponse(status_code=400, content={"error": "invalid_decision"})
        data = DeviceDecisionRequest(
            user_code=user_code,
            decision=cast(Literal["approve", "deny"], decision),
        )
        if data.decision == "approve":
            changed = await self.ClientGrantService.approve_device(data.user_code, user_id)
        else:
            changed = await self.ClientGrantService.deny_device(data.user_code, user_id)
        if not changed:
            return JSONResponse(status_code=400, content={"error": "invalid_or_expired_user_code"})
        status = "approved" if data.decision == "approve" else "denied"
        return JSONResponse(status_code=200, content={"status": status})

    @guard.suspicious_detection(enabled=False)
    @Get("/authorize")
    async def authorize_client(
        self,
        request: Request,
        response_type: str,
        client_id: str,
        redirect_uri: str,
        state: str,
        code_challenge: str,
        code_challenge_method: str,
        scope: str = "",
    ) -> Response:
        if (
            response_type != "code"
            or code_challenge_method != "S256"
            or not 16 <= len(state) <= 1024
            or not _PKCE_S256_CHALLENGE.fullmatch(code_challenge)
        ):
            return JSONResponse(status_code=400, content={"error": "invalid_request"})
        if client_id not in {
            settings.AUTH_EXTENSION_CLIENT_ID,
            settings.AUTH_MCP_CLIENT_ID,
        }:
            return JSONResponse(status_code=400, content={"error": "invalid_client"})
        if client_id == settings.AUTH_MCP_CLIENT_ID and scope and scope.split() != [
            "knowledge.documents.read"
        ]:
            return JSONResponse(status_code=400, content={"error": "invalid_scope"})
        if not _valid_oauth_redirect(client_id, redirect_uri):
            return JSONResponse(status_code=400, content={"error": "invalid_redirect_uri"})
        user_id = await self._current_user_id(request)
        if user_id is None:
            continuation = request.url.path
            if request.url.query:
                continuation += f"?{request.url.query}"
            return RedirectResponse(
                f"/sign/in?{urlencode({'next': continuation})}",
                status_code=302,
            )
        code = await self.ClientGrantService.create_authorization_code(
            client_id=client_id,
            user_id=user_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
        )
        callback = redirect_uri + ("&" if "?" in redirect_uri else "?") + urlencode(
            {"code": code, "state": state}
        )
        return RedirectResponse(callback, status_code=302)

    @Post("/token")
    async def token(
        self,
        grant_type: str = Form(...),
        client_id: str = Form(...),
        code: str | None = Form(None),
        redirect_uri: str | None = Form(None),
        code_verifier: str | None = Form(None),
        device_code: str | None = Form(None),
        refresh_token: str | None = Form(None),
        scope: str | None = Form(None),
    ) -> Response:
        user_id: int | None = None
        if (
            client_id in {settings.AUTH_MCP_CLIENT_ID, "bahia-mcp"}
            and scope
            and scope.split() != ["knowledge.documents.read"]
        ):
            return JSONResponse(status_code=400, content={"error": "invalid_scope"})
        if grant_type == "authorization_code":
            if (
                client_id
                not in {
                    settings.AUTH_EXTENSION_CLIENT_ID,
                    settings.AUTH_MCP_CLIENT_ID,
                }
                or not redirect_uri
                or not _valid_oauth_redirect(client_id, redirect_uri)
                or not code
                or not code_verifier
            ):
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            user_id = await self.ClientGrantService.consume_authorization_code(
                code=code,
                client_id=client_id,
                redirect_uri=redirect_uri,
                verifier=code_verifier,
            )
            if user_id is None:
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        elif grant_type == "urn:ietf:params:oauth:grant-type:device_code":
            if not device_code or client_id not in _device_client_ids():
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            status, user_id = await self.ClientGrantService.poll_device_code(
                device_code, client_id
            )
            if status != "approved" or user_id is None:
                return JSONResponse(status_code=400, content={"error": status})
        elif grant_type == "refresh_token":
            if not refresh_token:
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            tokens = await self.ClientSessionService.rotate_tokens(refresh_token, client_id)
            if tokens is None:
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            return _token_response(tokens, client_id)
        else:
            return JSONResponse(status_code=400, content={"error": "unsupported_grant_type"})

        user, error = await self.AuthService.get_user_by_id(user_id)
        if error or not user:
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        tokens: TokenResponse = await self.ClientSessionService.issue_tokens(
            user,
            client_id,
            scope=(
                "knowledge.documents.read"
                if client_id in {settings.AUTH_MCP_CLIENT_ID, "bahia-mcp"}
                else None
            ),
        )
        return _token_response(tokens, client_id)

    @Post("/revoke")
    async def revoke_client_session(
        self,
        refresh_token: str = Form(...),
        client_id: str = Form(...),
    ) -> JSONResponse:
        changed = await self.ClientSessionService.revoke(refresh_token, client_id)
        return JSONResponse(status_code=200, content={"revoked": bool(changed)})

    @Post("/refresh")
    async def refresh_token(self, request: Request, response: Response) -> JSONResponse:
        refresh_token = request.cookies.get("refresh_token")

        if not refresh_token:
            return JSONResponse(status_code=401, content={"detail": "Refresh token missing"})

        tokens = await self.ClientSessionService.rotate_tokens(
            refresh_token, WEB_CLIENT_ID
        )

        if tokens is None:
            resp = JSONResponse(status_code=401, content={"detail": "Invalid or expired refresh token"})
            resp.delete_cookie("access_token")
            resp.delete_cookie("refresh_token", path="/")
            return resp

        new_access_token, new_refresh_token = (
            tokens.access_token,
            tokens.refresh_token,
        )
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
        """Return identity and JWT TTLs for the active cookie session."""
        access_token = request.cookies.get("access_token")
        has_refresh_cookie = request.cookies.get("refresh_token") is not None
        if access_token:
            payload, _ = self.AuthService.decode_token(access_token)
            if payload is not None and not await self.ClientSessionService.is_active(
                getattr(payload, "sid", None)
            ):
                return JSONResponse(
                    status_code=401, content={"detail": "No hay sesión activa"}
                )
        info, error = self.AuthService.session_info(
            access_token=access_token, has_refresh_cookie=has_refresh_cookie
        )

        if error or not info:
            return JSONResponse(status_code=401, content={"detail": "No hay sesión activa"})
        return JSONResponse(status_code=200, content=info.model_dump(mode="json"))


def _device_client_ids() -> set[str]:
    return {
        client_id.strip()
        for client_id in settings.AUTH_DEVICE_CLIENT_IDS.split(",")
        if client_id.strip()
    }


def _valid_oauth_redirect(client_id: str, redirect_uri: str) -> bool:
    if client_id == settings.AUTH_EXTENSION_CLIENT_ID:
        return redirect_uri in {
            value.strip()
            for value in settings.AUTH_EXTENSION_REDIRECT_URIS.split(",")
            if value.strip()
        }
    if client_id != settings.AUTH_MCP_CLIENT_ID:
        return False
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(redirect_uri)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1"}
        and port is not None
        and 1 <= port <= 65535
        and parsed.path in _OPENCODE_REDIRECT_PATHS
        and parsed.username is None
        and parsed.password is None
        and not parsed.query
        and not parsed.fragment
    )


def _token_response(tokens: TokenResponse, client_id: str) -> JSONResponse:
    response = tokens.model_dump(mode="json")
    if client_id in {settings.AUTH_MCP_CLIENT_ID, "bahia-mcp"}:
        response["scope"] = "knowledge.documents.read"
    return JSONResponse(status_code=200, content=response)
