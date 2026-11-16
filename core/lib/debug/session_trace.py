"""Trazas efímeras de una ejecución de comandos de Knowledge.

A diferencia de ``DEBUG_TRACE``, que escribe líneas en el logger, estas
trazas existen solo en memoria y se publican por el canal de eventos para
que el socket autorizado las entregue al usuario que inició el run. La
captura es explícita (bandera de configuración) y se liga a un usuario y a
un identificador de ejecución; sin contexto no se publica nada.
"""

import json
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from core.config.settings import settings
from core.events import ChannelEvent

#: Canal interno donde se publican los eventos de una ejecución.
TRACE_CHANNEL = "knowledge:traces"

#: Cabecera opcional que liga una petición HTTP a un run de laboratorio.
TRACE_RUN_HEADER = "X-Bahia-Trace-Run"


@dataclass
class TraceContext:
    """Identidad y secuencia de la ejecución trazada en el contexto actual."""

    user_id: int
    run_id: str
    sequence: int = 0


_context: ContextVar[TraceContext | None] = ContextVar(
    "knowledge_test_trace", default=None
)


def trace_enabled() -> bool:
    """La captura solo ocurre si el despliegue la habilitó explícitamente."""
    return bool(getattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", False))


def normalize_trace_run_id(value: object) -> str | None:
    """Devuelve el UUID canónico del run, o ``None`` si no es un UUID."""
    if not isinstance(value, str):
        return None
    try:
        return str(UUID(value.strip()))
    except (ValueError, AttributeError, TypeError):
        return None


def is_trace_run_id(value: object) -> bool:
    return normalize_trace_run_id(value) is not None


def bind_test_trace(user_id: int, run_id: str):
    """Liga el contexto actual al usuario y run indicados."""
    normalized = normalize_trace_run_id(run_id)
    if normalized is None:
        raise ValueError("run_id must be a UUID")
    return _context.set(TraceContext(user_id=int(user_id), run_id=normalized))


def reset_test_trace(token) -> None:
    _context.reset(token)


def current_test_trace() -> TraceContext | None:
    return _context.get()


def emit_test_trace(event: str, **data) -> None:
    """Publica un evento estructurado si hay captura habilitada y contexto.

    Nunca interrumpe el flujo que traza: cualquier fallo al serializar o
    publicar se descarta.
    """
    try:
        context = _context.get()
        if context is None or not trace_enabled():
            return
        context.sequence += 1
        _publish(
            {
                "user_id": context.user_id,
                "run_id": context.run_id,
                "data": {
                    "run_id": context.run_id,
                    "sequence": context.sequence,
                    "occurred_at": datetime.now(timezone.utc).isoformat(),
                    "event": event,
                    "data": _json_safe(data),
                },
            }
        )
    except Exception:  # noqa: BLE001 — la traza no puede romper el comando
        return


def _json_safe(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _publish(payload: dict) -> None:
    ChannelEvent().emit_to(TRACE_CHANNEL).run(payload)
