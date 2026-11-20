"""SessionRefreshMiddleware — addon ASGI (patrón CSRFMiddleware).

Problema que resuelve: la navegación entre vistas es un page-load
server-rendered que NO pasa por el interceptor axios del frontend. Si el
usuario estuvo idle > ACCESS_TOKEN_EXPIRE_MINUTES, al cambiar de vista
`AuthShieldApp` hacía 302 a /sign/in (sign-out) sin intentar nunca el
refresh_token.

Este middleware, montado ANTES del routing, recupera la sesión de forma
transparente: si el access_token falta o está expirado y el refresh_token es
válido, rota el par vía `ClientSessionService.rotate_tokens()`, inyecta el access
token nuevo en el scope (para que el resolver de la página vea sesión
válida) y añade Set-Cookie con ambos tokens rotados a la respuesta.

Si el refresh también es inválido, deja pasar la request: el resolver hace
su 302 a /sign/in como siempre. Nunca actúa sobre el endpoint /auth/refresh
(propio) para no doble-rotar el par que la request ya está usando.

Seguridad: el cookie refresh_token es HttpOnly + SameSite=Lax con path="/"
(necesario para que viaje con las navegaciones de página); rotación en cada
recuperación, igual que /auth/refresh.
"""

from http.cookies import SimpleCookie
from typing import Any, MutableMapping

from starlette.types import ASGIApp, Receive, Scope, Send

from core.config.settings import settings

REFRESH_ENDPOINT_PATH = "/api/v1/auth/refresh"
# Sign-in/out write their own auth cookies. Rotating here too appends a second
# Set-Cookie pair, and the last one wins: sign-in could keep the previous
# account's tokens and sign-out could leave a freshly rotated live pair.
CREDENTIAL_MUTATION_PATHS = frozenset({"/partials/sign/in", "/partials/sign/out"})


def _cookie_header_from_scope(scope: Scope) -> tuple[bytes | None, int]:
    """Devuelve (valor del header cookie, índice en scope['headers']).

    El índice es -1 si no hay header cookie.
    """
    headers = scope.get("headers", [])
    for i, (name, value) in enumerate(headers):
        if name.lower() == b"cookie":
            return value, i
    return None, -1


def _parse_cookies(raw: bytes) -> SimpleCookie:
    jar = SimpleCookie()
    try:
        jar.load(raw.decode("latin-1"))
    except Exception:  # noqa: BLE001 — cookie malformado → sin cookies
        pass
    return jar


def _serialize_cookies(jar: SimpleCookie) -> bytes:
    return b"; ".join(
        f"{key}={morsel.value}".encode("latin-1") for key, morsel in jar.items()
    )


def _set_cookie_header(key: str, value: str) -> bytes:
    secure = "; Secure" if settings.COOKIE_SECURE else ""
    return f"{key}={value}; Path=/; HttpOnly; SameSite=Lax{secure}".encode("latin-1")


class SessionRefreshMiddleware:
    """ASGI middleware: recuperación de sesión en navegaciones server-rendered."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._auth_service: Any = None
        self._session_service: Any = None

    def _auth(self) -> Any:
        """Resuelve AuthService del contenedor IoC en el primer request.

        Lazy a propósito: en build_middleware_stack el contenedor puede no
        estar poblado aún (el orden de plugin_loader / auto_router varía).
        """
        if self._auth_service is None:
            from core.lib.register.container import resolve
            from src.modules.auth.services import AuthService

            self._auth_service = resolve(AuthService)
        return self._auth_service

    def _sessions(self) -> Any:
        if self._session_service is None:
            from core.lib.register.container import resolve
            from src.modules.auth.client_sessions.services import (
                ClientSessionService,
            )

            self._session_service = resolve(ClientSessionService)
        return self._session_service

    def _access_is_valid(self, access_token: str) -> bool:
        payload, error = self._auth().decode_token(access_token)
        return (
            error is None
            and payload is not None
            and getattr(payload, "type", "") == "access"
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Solo HTTP: los websockets (/sio/*) autentican por su propio resolver.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_cookie, cookie_index = _cookie_header_from_scope(scope)
        if not raw_cookie:
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path.startswith(REFRESH_ENDPOINT_PATH) or path.rstrip(
            "/"
        ) in CREDENTIAL_MUTATION_PATHS:
            # No doble-rotar: esta request YA escribe su propio par de cookies.
            await self.app(scope, receive, send)
            return

        jar = _parse_cookies(raw_cookie)
        access = jar.get("access_token")
        refresh = jar.get("refresh_token")

        if refresh is None:
            await self.app(scope, receive, send)
            return
        if access is not None and self._access_is_valid(access.value):
            await self.app(scope, receive, send)
            return

        from src.modules.auth.client_sessions.services import WEB_CLIENT_ID

        tokens = await self._sessions().rotate_tokens(refresh.value, WEB_CLIENT_ID)
        if tokens is None:
            # Refresh inválido/expirado o sesión revocada → dejar pasar:
            # AuthShieldApp hace su 302 a /sign/in (flujo de sign-out intacto).
            await self.app(scope, receive, send)
            return

        new_access, new_refresh = tokens.access_token, tokens.refresh_token

        # Inyectar el par nuevo en el scope para el request actual: el
        # resolver de la página decodifica cookies desde los headers.
        jar["access_token"] = new_access
        jar["refresh_token"] = new_refresh
        new_cookie_header = _serialize_cookies(jar)
        headers = list(scope.get("headers", []))
        if cookie_index >= 0:
            headers[cookie_index] = (headers[cookie_index][0], new_cookie_header)
        else:
            headers.append((b"cookie", new_cookie_header))
        scope["headers"] = headers

        # Adjuntar Set-Cookie de ambos tokens a la respuesta (patrón CSRF):
        # el browser queda con el par rotado sin que la página lo sepa.
        new_cookies = [
            _set_cookie_header("access_token", new_access),
            _set_cookie_header("refresh_token", new_refresh),
        ]

        async def send_wrapper(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                response_headers = list(message.get("headers", []))
                response_headers.extend(
                    (b"set-cookie", value) for value in new_cookies
                )
                message["headers"] = response_headers
            await send(message)

        await self.app(scope, receive, send_wrapper)