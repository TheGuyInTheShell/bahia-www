"""Trazas de depuración genéricas, apagadas por defecto.

Cualquier flujo puede emitir eventos con ``trace(event, **fields)``. El
logger registra el evento, sus campos y el ``correlation_id`` activo, que la
capa HTTP liga a la petición. Activar ``DEBUG_TRACE`` es una decisión
explícita: no se escriben trazas en producción sin pedirlo.
"""

import json
from contextvars import ContextVar

from loguru import logger

from core.config.settings import settings

#: Marca que distingue estas trazas del resto de la aplicación.
PREFIX = "debug_trace"

#: Identificador de la petición en curso, ligado por la capa de entrada.
_correlation: ContextVar[str] = ContextVar("debug_correlation", default="")


def bind_correlation(value: str):
    """Liga un identificador a las trazas del contexto actual."""
    return _correlation.set(value)


def reset_correlation(token) -> None:
    """Restaura el identificador anterior al contexto."""
    _correlation.reset(token)


def current_correlation() -> str:
    """Identificador ligado al contexto actual, o cadena vacía."""
    return _correlation.get()


def preview(value: str, *, limit: int | None = None) -> str:
    """Extracto acotado de un texto, con marca visible de truncamiento."""
    bound = settings.DEBUG_TRACE_CHARS if limit is None else limit
    if bound <= 0:
        return ""
    if len(value) <= bound:
        return value
    return value[:bound] + "…"


def trace(event: str, **fields) -> None:
    """Emite un evento de depuración solo si ``DEBUG_TRACE`` está activo."""
    if not settings.DEBUG_TRACE:
        return
    payload = {"correlation_id": current_correlation(), **fields}
    rendered = json.dumps(payload, ensure_ascii=False, default=str, sort_keys=True)
    logger.opt(depth=1).debug(f"{PREFIX} {event} {rendered}")
