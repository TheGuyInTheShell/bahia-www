"""Registro de peticiones HTTP para localizar clientes mal configurados.

Una llamada incorrecta se reconoce por lo que envía el cliente: método, ruta,
``Host``, dirección de origen y ``User-Agent``. El middleware registra siempre
las peticiones que no encuentran ruta y las de health que no responden 2xx;
el resto solo se registra con ``DEBUG_TRACE`` activo.
"""

import json
import time
import uuid

from loguru import logger
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .trace import bind_correlation, reset_correlation, trace

CORRELATION_HEADER = b"x-correlation-id"

#: Marca que distingue estos registros del resto de la aplicación.
PREFIX = "request_trace"

#: Las peticiones de health se vigilan: son las que consultan las probes.
HEALTH_MARKER = "health"


def _header(scope: Scope, name: bytes) -> str:
    """Valor de un header del scope, o cadena vacía."""
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return value.decode("latin-1")
    return ""


class RequestTraceMiddleware:
    """Registra la petición entrante y el estado con el que termina."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        token = bind_correlation(
            _header(scope, CORRELATION_HEADER) or uuid.uuid4().hex
        )
        started = time.perf_counter()
        status = 0
        error = ""

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            # El error middleware vive por dentro: aquí aún no hay respuesta.
            status = 500
            error = type(exc).__name__
            raise
        finally:
            fields = {
                "method": scope.get("method", ""),
                "path": path,
                "query": scope.get("query_string", b"").decode("latin-1"),
                "host": _header(scope, b"host"),
                "forwarded_for": _header(scope, b"x-forwarded-for"),
                "client": (scope.get("client") or ("", 0))[0],
                "user_agent": _header(scope, b"user-agent"),
                "status": status,
                "error": error,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            }
            suspicious = status in (404, 405) or (
                HEALTH_MARKER in path and not 200 <= status < 300
            )
            if suspicious:
                rendered = json.dumps(fields, ensure_ascii=False, sort_keys=True)
                logger.warning(f"{PREFIX} {rendered}")
            else:
                trace("request", **fields)
            reset_correlation(token)
