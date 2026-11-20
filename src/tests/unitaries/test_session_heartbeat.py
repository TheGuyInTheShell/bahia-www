"""
Tests del heartbeat de sesión: SessionRefreshMiddleware (src/addons/session/)
y AuthService.session_info.

Escenario que cubre: el usuario está idle > ACCESS_TOKEN_EXPIRE_MINUTES y
cambia de vista (page-load server-rendered). Antes: AuthShieldApp hacía 302
a /sign/in (sign-out). Ahora: el middleware recupera la sesión rotando el
par de tokens antes de que el resolver la evalúe.
"""

from http.cookies import SimpleCookie
from typing import Any

import pytest
from starlette.types import Message, Scope

from src.addons.session.middleware import SessionRefreshMiddleware
from src.modules.auth.exceptions import TokenExpiredError, TokenError
from src.modules.auth.services import AuthService


USER_CLAIMS = {
    "sub": "testuser",
    "email": "testuser@example.com",
    "role": 1,
    "full_name": "Test User",
    "id": 1,
}


def make_scope(
    path: str = "/dashboard",
    access: str | None = None,
    refresh: str | None = None,
) -> Scope:
    cookies = []
    if access is not None:
        cookies.append(f"access_token={access}")
    if refresh is not None:
        cookies.append(f"refresh_token={refresh}")
    headers = [(b"cookie", "; ".join(cookies).encode())] if cookies else []
    return {"type": "http", "method": "GET", "path": path, "headers": headers}


class Recorder:
    """App ASGI stub: captura el scope que recibe y responde 200."""

    def __init__(self) -> None:
        self.scope: Scope | None = None

    async def __call__(self, scope: Scope, receive: Any, send: Any) -> None:
        self.scope = scope
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


async def run_middleware(
    middleware: SessionRefreshMiddleware, scope: Scope
) -> list[Message]:
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    await middleware(scope, receive, send)
    return sent


def scope_cookie_header(scope: Scope | None) -> str:
    if scope is None:
        return ""
    for name, value in scope["headers"]:
        if name.lower() == b"cookie":
            return value.decode()
    return ""


def set_cookie_headers(sent: list[Message]) -> list[str]:
    out = []
    for message in sent:
        if message["type"] == "http.response.start":
            out.extend(
                value.decode()
                for name, value in message.get("headers", [])
                if name.lower() == b"set-cookie"
            )
    return out


@pytest.fixture
def service() -> AuthService:
    return AuthService()


class FakeSessionService:
    """Rotación server-side mínima para aislar el middleware de la BD."""

    def __init__(self, auth: AuthService, valid: bool = True) -> None:
        self.auth = auth
        self.valid = valid
        self.rotations: list[tuple[str, str]] = []

    async def rotate_tokens(self, refresh_token: str, client_id: str):
        from src.api.auth.types import TokenResponse
        import time

        self.rotations.append((refresh_token, client_id))
        if not self.valid:
            return None
        claims = {**USER_CLAIMS, "sid": "session-abc", "client_id": client_id}
        access_token, _ = self.auth.create_token(data=claims)
        refresh_token_new, _ = self.auth.create_refresh_token(data=claims)
        assert access_token and refresh_token_new
        return TokenResponse(
            access_token=access_token,
            expires_in=3600,
            refresh_token=refresh_token_new,
        )


def install_session_service(monkeypatch, fake: FakeSessionService) -> None:
    from core.lib.register import container

    real_resolve = container.resolve

    def fake_resolve(cls, _real=real_resolve):
        if cls.__name__ == "ClientSessionService":
            return fake
        return _real(cls)

    monkeypatch.setattr(container, "resolve", fake_resolve)


@pytest.fixture
def valid_refresh(service: AuthService) -> str:
    token, error = service.create_refresh_token(data=USER_CLAIMS)
    assert error is None and token
    return token


@pytest.fixture
def expired_access(service: AuthService) -> str:
    token, error = service.create_token(data=USER_CLAIMS, expires_time=-10)
    assert error is None and token
    return token


@pytest.fixture
def valid_access(service: AuthService) -> str:
    token, error = service.create_token(data=USER_CLAIMS)
    assert error is None and token
    return token


def test_session_info_valid_token(service: AuthService, valid_access: str):
    info, error = service.session_info(access_token=valid_access, has_refresh_cookie=True)

    assert error is None
    assert info is not None
    assert info.sub == "testuser"
    assert info.role == 1
    assert info.seconds_remaining > 0
    assert info.expires_at is not None
    assert info.issued_at is not None
    assert info.has_refresh_cookie is True


def test_session_info_expired_token(service: AuthService, expired_access: str):
    info, error = service.session_info(access_token=expired_access)

    assert info is None
    assert isinstance(error, TokenExpiredError)


def test_session_info_missing_token(service: AuthService):
    info, error = service.session_info(access_token=None)

    assert info is None
    assert error is not None


def test_session_info_rejects_refresh_type(service: AuthService, valid_refresh: str):
    info, error = service.session_info(access_token=valid_refresh)

    assert info is None
    assert isinstance(error, TokenError)


# ── SessionRefreshMiddleware ────────────────────────────────────────────────


async def test_middleware_recovers_expired_session(
    service: AuthService, expired_access: str, valid_refresh: str, monkeypatch
):
    session_service = FakeSessionService(service)
    install_session_service(monkeypatch, session_service)
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = make_scope(access=expired_access, refresh=valid_refresh)

    sent = await run_middleware(middleware, scope)

    assert session_service.rotations == [(valid_refresh, "bahia-web")]

    # 1. El downstream (resolver) recibió un access token nuevo y válido.
    assert recorder.scope is not None
    jar = SimpleCookie()
    jar.load(scope_cookie_header(recorder.scope))
    new_access = jar["access_token"].value
    assert new_access != expired_access
    payload, error = service.decode_token(new_access)
    assert error is None and payload is not None
    assert payload.type == "access"

    # 2. La respuesta adjunta Set-Cookie con ambos tokens rotados.
    cookies = set_cookie_headers(sent)
    assert any(c.startswith("access_token=") for c in cookies)
    refresh_cookie = next(c for c in cookies if c.startswith("refresh_token="))
    assert "Path=/" in refresh_cookie
    assert "HttpOnly" in refresh_cookie
    assert "SameSite=Lax" in refresh_cookie


async def test_middleware_passthrough_when_access_valid(valid_access: str, valid_refresh: str):
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = make_scope(access=valid_access, refresh=valid_refresh)

    sent = await run_middleware(middleware, scope)

    assert scope_cookie_header(recorder.scope) == scope_cookie_header(scope)
    assert set_cookie_headers(sent) == []


async def test_middleware_passthrough_when_refresh_invalid(
    expired_access: str, service: AuthService, monkeypatch
):
    install_session_service(monkeypatch, FakeSessionService(service, valid=False))
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = make_scope(access=expired_access, refresh="not-a-jwt")

    sent = await run_middleware(middleware, scope)

    # Sin recuperación: el resolver hará su 302 a /sign/in (flujo intacto).
    assert scope_cookie_header(recorder.scope) == scope_cookie_header(scope)
    assert set_cookie_headers(sent) == []


@pytest.mark.parametrize("path", ["/partials/sign/in", "/partials/sign/out"])
async def test_middleware_never_overrides_credential_mutation(
    path: str, expired_access: str, valid_refresh: str, service: AuthService, monkeypatch
):
    """Sign-in/out write their own cookies: rotating here would win the last
    Set-Cookie and leave the previous account authenticated."""
    session_service = FakeSessionService(service)
    install_session_service(monkeypatch, session_service)
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = make_scope(path=path, access=expired_access, refresh=valid_refresh)

    sent = await run_middleware(middleware, scope)

    assert session_service.rotations == []
    assert set_cookie_headers(sent) == []
    assert scope_cookie_header(recorder.scope) == scope_cookie_header(scope)


async def test_middleware_passthrough_without_refresh_cookie(expired_access: str):
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = make_scope(access=expired_access)

    sent = await run_middleware(middleware, scope)

    assert scope_cookie_header(recorder.scope) == scope_cookie_header(scope)
    assert set_cookie_headers(sent) == []


async def test_middleware_exempt_refresh_endpoint(
    expired_access: str, valid_refresh: str
):
    """El propio /auth/refresh rota el par: el middleware no debe doble-rotar."""
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = make_scope(
        path="/api/v1/auth/refresh", access=expired_access, refresh=valid_refresh
    )

    sent = await run_middleware(middleware, scope)

    assert scope_cookie_header(recorder.scope) == scope_cookie_header(scope)
    assert set_cookie_headers(sent) == []


async def test_middleware_passthrough_non_http():
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = {"type": "websocket", "path": "/sio", "headers": []}

    sent = await run_middleware(middleware, scope)

    assert recorder.scope is scope
    assert set_cookie_headers(sent) == []


async def test_middleware_recovers_when_access_missing(
    valid_refresh: str, service: AuthService, monkeypatch
):
    """Access borrado/ausente + refresh válido → también recupera sesión."""
    install_session_service(monkeypatch, FakeSessionService(service))
    recorder = Recorder()
    middleware = SessionRefreshMiddleware(recorder)
    scope = make_scope(refresh=valid_refresh)

    sent = await run_middleware(middleware, scope)

    assert recorder.scope is not None
    jar = SimpleCookie()
    jar.load(scope_cookie_header(recorder.scope))
    assert "access_token" in jar
    assert set_cookie_headers(sent)