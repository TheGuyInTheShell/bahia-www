from html import escape
import re
import secrets
from typing import Literal, cast
from urllib.parse import urlencode, urlsplit

from fastapi import Form, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from core.config.settings import settings
from core.lib.decorators import Get, Post
from core.lib.decorators.services import Services
from core.lib.register import Controller
from core.security.guards import guard

from src.api.auth.helpers import (
    OAuthClient,
    authenticate_oauth_client,
    oauth_redirect_allowed,
    resolve_oauth_client,
)
from src.api.auth.types import (
    DeviceCodeRequest,
    DeviceDecisionRequest,
    TokenResponse,
)
from src.modules.auth.client_grants.services import ClientGrantService
from src.modules.auth.client_sessions.services import (
    ClientSessionService,
    WEB_CLIENT_ID,
)
from src.modules.auth.oauth_clients import (
    is_mcp_oauth_client,
    trusted_cimd_host,
)
from src.modules.auth.services import AuthService

_PKCE_S256_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_MAX_OAUTH_STATE_LENGTH = 2048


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
        if not _is_device_client_id(data.client_id, allowed):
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
        resource: str | None = None,
    ) -> Response:
        if (
            response_type != "code"
            or code_challenge_method != "S256"
            or not 16 <= len(state) <= _MAX_OAUTH_STATE_LENGTH
            or not _PKCE_S256_CHALLENGE.fullmatch(code_challenge)
        ):
            return JSONResponse(status_code=400, content={"error": "invalid_request"})
        oauth_client = await resolve_oauth_client(client_id)
        if oauth_client is None:
            return JSONResponse(status_code=400, content={"error": "invalid_client"})
        if scope and (
            not oauth_client.is_mcp
            or scope.split() != ["knowledge.documents.read"]
        ):
            return JSONResponse(status_code=400, content={"error": "invalid_scope"})
        if oauth_client.is_mcp and not _valid_mcp_resource(resource):
            return JSONResponse(status_code=400, content={"error": "invalid_target"})
        if not oauth_client.is_mcp and resource is not None:
            return JSONResponse(status_code=400, content={"error": "invalid_target"})
        if not oauth_redirect_allowed(oauth_client, redirect_uri):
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
        if oauth_client.is_mcp:
            return _authorization_consent(
                request,
                oauth_client,
                redirect_uri,
                state,
                code_challenge,
                scope or "knowledge.documents.read",
                resource,
            )
        return await self._issue_authorization_code(
            oauth_client,
            user_id,
            redirect_uri,
            state,
            code_challenge,
        )

    @guard.suspicious_detection(enabled=False)
    @Post("/authorize/decision")
    async def decide_oauth_authorization(
        self,
        request: Request,
        csrf_token: str = Form(...),
        decision: str = Form(...),
        response_type: str = Form(...),
        client_id: str = Form(...),
        redirect_uri: str = Form(...),
        state: str = Form(...),
        code_challenge: str = Form(...),
        code_challenge_method: str = Form(...),
        scope: str = Form(""),
        resource: str | None = Form(None),
    ) -> Response:
        expected_csrf = getattr(request.state, "csrf_token", "")
        if (
            not csrf_token
            or not expected_csrf
            or not secrets.compare_digest(csrf_token, expected_csrf)
        ):
            return JSONResponse(status_code=403, content={"error": "csrf_failed"})
        oauth_client = await resolve_oauth_client(client_id)
        if oauth_client is None:
            return JSONResponse(status_code=400, content={"error": "invalid_client"})
        if (
            decision not in {"approve", "deny"}
            or response_type != "code"
            or code_challenge_method != "S256"
            or not 16 <= len(state) <= _MAX_OAUTH_STATE_LENGTH
            or not _PKCE_S256_CHALLENGE.fullmatch(code_challenge)
            or not oauth_redirect_allowed(oauth_client, redirect_uri)
        ):
            return JSONResponse(status_code=400, content={"error": "invalid_request"})
        if scope and (
            not oauth_client.is_mcp
            or scope.split() != ["knowledge.documents.read"]
        ):
            return JSONResponse(status_code=400, content={"error": "invalid_scope"})
        if oauth_client.is_mcp and not _valid_mcp_resource(resource):
            return JSONResponse(status_code=400, content={"error": "invalid_target"})
        if not oauth_client.is_mcp and resource is not None:
            return JSONResponse(status_code=400, content={"error": "invalid_target"})
        user_id = await self._current_user_id(request)
        if user_id is None:
            return JSONResponse(status_code=401, content={"error": "login_required"})
        if decision == "deny":
            return _authorization_error_redirect(redirect_uri, state)
        return await self._issue_authorization_code(
            oauth_client,
            user_id,
            redirect_uri,
            state,
            code_challenge,
        )

    async def _issue_authorization_code(
        self,
        oauth_client: OAuthClient,
        user_id: int,
        redirect_uri: str,
        state: str,
        code_challenge: str,
    ) -> RedirectResponse:
        code = await self.ClientGrantService.create_authorization_code(
            client_id=oauth_client.client_id,
            user_id=user_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
        )
        callback = redirect_uri + ("&" if "?" in redirect_uri else "?") + urlencode(
            {"code": code, "state": state}
        )
        return RedirectResponse(callback, status_code=302)

    @guard.suspicious_detection(enabled=False)
    @Post("/token")
    async def token(
        self,
        request: Request,
        grant_type: str = Form(...),
        client_id: str | None = Form(None),
        code: str | None = Form(None),
        redirect_uri: str | None = Form(None),
        code_verifier: str | None = Form(None),
        device_code: str | None = Form(None),
        refresh_token: str | None = Form(None),
        scope: str | None = Form(None),
        client_secret: str | None = Form(None),
        resource: str | None = Form(None),
    ) -> Response:
        user_id: int | None = None
        oauth_client: OAuthClient | None = None
        is_device_refresh = (
            grant_type == "refresh_token"
            and _is_device_client_id(client_id)
            and client_secret is None
            and not request.headers.get("authorization")
        )
        if grant_type in {"authorization_code", "refresh_token"} and not is_device_refresh:
            oauth_client = await authenticate_oauth_client(
                request, client_id, client_secret
            )
            if oauth_client is None:
                return JSONResponse(
                    status_code=401, content={"error": "invalid_client"}
                )
            client_id = oauth_client.client_id
            if scope and (
                not oauth_client.is_mcp
                or scope.split() != ["knowledge.documents.read"]
            ):
                return JSONResponse(
                    status_code=400, content={"error": "invalid_scope"}
                )
            if oauth_client.is_mcp and not _valid_mcp_resource(resource):
                return JSONResponse(
                    status_code=400, content={"error": "invalid_target"}
                )
            if not oauth_client.is_mcp and resource is not None:
                return JSONResponse(
                    status_code=400, content={"error": "invalid_target"}
                )
        elif is_device_refresh:
            is_device_mcp_client = is_mcp_oauth_client(client_id)
            if scope and (
                not is_device_mcp_client
                or scope.split() != ["knowledge.documents.read"]
            ):
                return JSONResponse(
                    status_code=400, content={"error": "invalid_scope"}
                )
            if is_device_mcp_client and not _valid_mcp_resource(resource):
                return JSONResponse(
                    status_code=400, content={"error": "invalid_target"}
                )
            if not is_device_mcp_client and resource is not None:
                return JSONResponse(
                    status_code=400, content={"error": "invalid_target"}
                )
        if grant_type == "urn:ietf:params:oauth:grant-type:device_code":
            if (
                not client_id
                or not _is_device_client_id(client_id)
                or client_secret is not None
                or request.headers.get("authorization")
            ):
                return JSONResponse(
                    status_code=400, content={"error": "invalid_grant"}
                )
            is_device_mcp_client = is_mcp_oauth_client(client_id)
            if scope and (
                not is_device_mcp_client
                or scope.split() != ["knowledge.documents.read"]
            ):
                return JSONResponse(
                    status_code=400, content={"error": "invalid_scope"}
                )
            if is_device_mcp_client and not _valid_mcp_resource(resource):
                return JSONResponse(
                    status_code=400, content={"error": "invalid_target"}
                )
            if not is_device_mcp_client and resource is not None:
                return JSONResponse(
                    status_code=400, content={"error": "invalid_target"}
                )
        if grant_type == "authorization_code":
            if (
                oauth_client is None
                or not redirect_uri
                or not oauth_redirect_allowed(oauth_client, redirect_uri)
                or not code
                or not code_verifier
            ):
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            user_id = await self.ClientGrantService.consume_authorization_code(
                code=code,
                client_id=oauth_client.client_id,
                redirect_uri=redirect_uri,
                verifier=code_verifier,
            )
            if user_id is None:
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        elif grant_type == "urn:ietf:params:oauth:grant-type:device_code":
            if (
                not device_code
                or not client_id
                or not _is_device_client_id(client_id)
            ):
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            status, user_id = await self.ClientGrantService.poll_device_code(
                device_code, client_id
            )
            if status != "approved" or user_id is None:
                return JSONResponse(status_code=400, content={"error": status})
        elif grant_type == "refresh_token":
            if not refresh_token or not client_id:
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            tokens = await self.ClientSessionService.rotate_tokens(refresh_token, client_id)
            if tokens is None:
                return JSONResponse(status_code=400, content={"error": "invalid_grant"})
            return _token_response(
                tokens,
                client_id,
                (oauth_client is not None and oauth_client.is_mcp)
                or is_mcp_oauth_client(client_id),
            )
        else:
            if grant_type != "urn:ietf:params:oauth:grant-type:device_code":
                return JSONResponse(
                    status_code=400, content={"error": "unsupported_grant_type"}
                )

        if not client_id:
            return JSONResponse(status_code=400, content={"error": "invalid_client"})
        user, error = await self.AuthService.get_user_by_id(user_id)
        if error or not user:
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        tokens: TokenResponse = await self.ClientSessionService.issue_tokens(
            user,
            client_id,
            scope=(
                "knowledge.documents.read"
                if (
                    (oauth_client is not None and oauth_client.is_mcp)
                    or is_mcp_oauth_client(client_id)
                )
                else None
            ),
        )
        return _token_response(
            tokens,
            client_id,
            (oauth_client is not None and oauth_client.is_mcp)
            or is_mcp_oauth_client(client_id),
        )

    @Post("/revoke")
    async def revoke_client_session(
        self,
        request: Request,
        token: str | None = Form(None),
        refresh_token: str | None = Form(None),
        client_id: str | None = Form(None),
        client_secret: str | None = Form(None),
    ) -> JSONResponse:
        refresh_token = token or refresh_token
        oauth_client = await authenticate_oauth_client(
            request, client_id, client_secret
        )
        if oauth_client is not None:
            client_id = oauth_client.client_id
        elif (
            request.headers.get("authorization")
            or client_secret is not None
            or not _is_device_client_id(client_id)
        ):
            return JSONResponse(status_code=401, content={"error": "invalid_client"})
        if not client_id:
            return JSONResponse(status_code=401, content={"error": "invalid_client"})
        if not refresh_token:
            return JSONResponse(status_code=200, content={})
        await self.ClientSessionService.revoke(refresh_token, client_id)
        return JSONResponse(status_code=200, content={})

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


def _is_device_client_id(
    client_id: str | None,
    allowed: set[str] | None = None,
) -> bool:
    if not client_id:
        return False
    registered_clients = allowed if allowed is not None else _device_client_ids()
    return (
        client_id in registered_clients
        and client_id not in settings.AUTH_OAUTH_CONFIDENTIAL_CLIENTS
        and client_id
        not in {settings.AUTH_EXTENSION_CLIENT_ID, settings.AUTH_MCP_CLIENT_ID}
        and trusted_cimd_host(client_id) is None
    )


def _authorization_consent(
    request: Request,
    oauth_client: OAuthClient,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    scope: str,
    resource: str | None,
) -> HTMLResponse:
    def hidden(name: str, value: str) -> str:
        return (
            f'<input type="hidden" name="{name}" '
            f'value="{escape(value, quote=True)}">'
        )

    csrf_token = escape(getattr(request.state, "csrf_token", ""), quote=True)
    try:
        client_name = urlsplit(oauth_client.client_id).hostname
    except ValueError:
        client_name = None
    client_name = client_name or oauth_client.client_id
    fields = [
        hidden("response_type", "code"),
        hidden("client_id", oauth_client.client_id),
        hidden("redirect_uri", redirect_uri),
        hidden("state", state),
        hidden("code_challenge", code_challenge),
        hidden("code_challenge_method", "S256"),
        hidden("scope", scope),
    ]
    if resource is not None:
        fields.append(hidden("resource", resource))
    return HTMLResponse(
        "<main><h1>Autorizar acceso a Knowledge</h1>"
        f"<p><strong>{escape(client_name)}</strong> solicita permiso para leer "
        "documentos de Knowledge.</p>"
        '<form method="post" action="/api/v1/auth/authorize/decision">'
        f'<input type="hidden" name="csrf_token" value="{csrf_token}">'
        f'{"".join(fields)}'
        '<button name="decision" value="approve">Autorizar</button>'
        '<button name="decision" value="deny">Denegar</button>'
        "</form></main>"
    )


def _authorization_error_redirect(redirect_uri: str, state: str) -> RedirectResponse:
    separator = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(
        f"{redirect_uri}{separator}{urlencode({'error': 'access_denied', 'state': state})}",
        status_code=302,
    )


def _valid_mcp_resource(resource: str | None) -> bool:
    return resource is None or resource == f"{settings.URL.rstrip('/')}/mcp/"


def _token_response(
    tokens: TokenResponse, client_id: str, is_mcp_client: bool = False
) -> JSONResponse:
    response = tokens.model_dump(mode="json")
    response["token_type"] = "bearer"
    if is_mcp_client or is_mcp_oauth_client(client_id):
        response["scope"] = "knowledge.documents.read"
    return JSONResponse(status_code=200, content=response)
