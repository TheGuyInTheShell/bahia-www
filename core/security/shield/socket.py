"""Shield para WebSockets: spec declarativo, sesiones de identidad y guard.

Contrato:
    @Sio.on("evento")
    @Shield.socket(name="ns.evento", action="subscribe", type="socket",
                   description="...")
    async def handler(self, sid, data=None): ...

Deny-by-default: en una clase con `@Shield.register(context=...)`, todo
handler con `__ws_event__` sin `__shield_socket__` es denegado
(`undocumented_event`). Clase legacy sin contexto Shield queda abierta.
"""

import functools
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Optional

from starlette.requests import Request  # noqa: F401 — tipado de environ no aplica

from .provider import ResolverProvider


# ---------------------------------------------------------------------------
# Contratos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SocketSpec:
    """Marker inmutable que añade `@Shield.socket` sobre un handler."""

    name: str
    action: str
    type: str
    description: str
    scopes: Optional[tuple] = None
    resolver: Optional[ResolverProvider] = None
    context_holder: list = field(default_factory=lambda: [None])


class SocketResolverProvider(ResolverProvider):
    """Resuelve permisos sobre conexiones/eventos de Socket.IO."""

    def resolve(self, name: str, type_str: str, action: str, context: str, scopes, **kwargs: Any):
        raise NotImplementedError(
            "Resolvers de socket deben exponerse vía resolve_socket(SocketContext)."
        )

    async def resolve_socket(self, ctx: "SocketContext") -> bool:
        raise NotImplementedError


@dataclass
class SocketContext:
    """Contexto completo entregado al resolver por cada llamada."""

    name: str
    action: str
    type_str: str
    context: str
    scopes: Optional[tuple]
    sid: str
    namespace: str
    environ: Optional[dict] = None  # solo action="connection"
    auth: Any = None                # solo action="connection"
    data: Any = None                # payload del evento
    claims: Optional[dict] = None   # identidad (bind en connection)


# ---------------------------------------------------------------------------
# Sesiones de identidad por conexión
# ---------------------------------------------------------------------------

socket_sessions: dict[tuple[str, str], dict] = {}


def bind_session(namespace: str, sid: str, claims: dict) -> None:
    socket_sessions[(namespace, sid)] = claims


def unbind_session(namespace: str, sid: str) -> None:
    socket_sessions.pop((namespace, sid), None)


def get_session(namespace: str, sid: str) -> Optional[dict]:
    return socket_sessions.get((namespace, sid))


def access_token_from_environ(environ: Optional[dict]) -> Optional[str]:
    """Extrae access_token del header Cookie del handshake (WSGI-style)."""
    from http.cookies import SimpleCookie

    raw = (environ or {}).get("HTTP_COOKIE") or ""
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except Exception:  # noqa: BLE001 — cookie malformado → sin token
        return None
    morsel = jar.get("access_token")
    if not morsel or not morsel.value.strip():
        return None
    return morsel.value


# ---------------------------------------------------------------------------
# Guard genérico instalado por auto_router_sockets
# ---------------------------------------------------------------------------

ERROR_EVENT = "socket_error"


async def _emit_error(sio, namespace: str, sid: str, code: str, name: str) -> None:
    await sio.emit(
        ERROR_EVENT,
        {"code": code, "name": name},
        room=sid,
        namespace=namespace,
    )


def wrap_socket_handler(
    bound: Callable,
    spec: SocketSpec,
    resolver: ResolverProvider,
    sio: Any,
    namespace: str,
    cls_protected: bool,
) -> Callable:
    """Envuelve el handler aplicando las reglas deny-by-default del contrato.

    - action == "connection": resuelve JWT desde environ; fallo → rechaza handshake.
    - otros actions: exige sesión activa + resolve_socket(ctx); fallo → socket_error.
    """
    is_connection = spec.action == "connection"

    if not hasattr(resolver, "resolve_socket"):
        raise TypeError(
            f"El resolver para '{spec.name}' no implementa resolve_socket "
            "(requiere SocketResolverProvider)."
        )

    async def guarded(sid: str, *rest: Any) -> Any:
        if is_connection:
            environ = rest[0] if rest else {}
            auth = rest[1] if len(rest) > 1 else None
            ctx = SocketContext(
                name=spec.name, action=spec.action, type_str=spec.type,
                context=_context(spec), scopes=spec.scopes,
                sid=sid, namespace=namespace,
                environ=environ if isinstance(environ, dict) else {},
                auth=auth,
            )
            allowed = await resolver.resolve_socket(ctx)
            if not allowed:
                raise ConnectionRefusedError("unauthorized")
            try:
                result = await bound(sid, *rest)
            except Exception:
                unbind_session(namespace, sid)
                raise
            if result is False:
                unbind_session(namespace, sid)
                return result
            bind_session(namespace, sid, ctx.claims or {})
            return result

        claims = get_session(namespace, sid)
        if claims is None:
            await _emit_error(sio, namespace, sid, "no_session", spec.name)
            return None

        ctx = SocketContext(
            name=spec.name, action=spec.action, type_str=spec.type,
            context=_context(spec), scopes=spec.scopes,
            sid=sid, namespace=namespace,
            data=rest[0] if rest else None,
            claims=claims,
        )
        if not await resolver.resolve_socket(ctx):
            await _emit_error(sio, namespace, sid, "forbidden", spec.name)
            return None
        return await bound(sid, *rest)

    return functools.wraps(bound)(guarded)


def make_undocumented_guard(sio: Any, namespace: str, event: str, cls_context: str) -> Callable:
    """Handler-cierre para eventos definidos sin spec en clase protegida."""

    async def denied(sid: str, *rest: Any) -> None:
        await _emit_error(sio, namespace, sid, "undocumented_event", event)

    return denied


def cleanup_session(namespace: str, sid: str) -> None:
    """Liberar identidad de la conexión (llamar en disconnect)."""
    unbind_session(namespace, sid)


def _context(spec: SocketSpec) -> str:
    return spec.context_holder[0] or ""


def register_spec_context(spec: SocketSpec, context: str) -> None:
    """Inyección tardía del contexto (llamado desde Shield.register)."""
    spec.context_holder[0] = context

def access_token_from_socket(ctx: SocketContext) -> Optional[str]:
    """Extract a handshake JWT, rejecting malformed supplied auth payloads.

    An absent or empty auth object preserves cookie-based clients. A
    non-empty auth object is authoritative: malformed credentials do not
    fall back to a cookie.
    """
    auth = ctx.auth
    if auth is None or auth == {}:
        return access_token_from_environ(ctx.environ)
    if not isinstance(auth, dict):
        return None

    token = auth.get("token") or auth.get("access_token")
    if isinstance(token, str) and token.strip():
        return token.strip()

    authorization = auth.get("Authorization") or auth.get("authorization")
    if isinstance(authorization, str):
        scheme, separator, value = authorization.strip().partition(" ")
        if separator and scheme.lower() == "bearer" and value.strip():
            return value.strip()
    return None
