"""Socket de trazas efímeras de comandos de Knowledge.

El backend decide el destino: el usuario autenticado sale de la sesión JWT
del handshake y el run del payload. Cada run tiene su propia sala, de modo
que dos usuarios o dos ejecuciones concurrentes nunca comparten eventos.
"""

from typing import Any

from core.lib.debug.session_trace import (
    TRACE_CHANNEL,
    normalize_trace_run_id,
    trace_enabled,
)
from core.lib.decorators.events import Channel
from core.lib.decorators.ws import Sio
from core.lib.register.websocket import WebSocket
from core.security.shield import Shield
from core.security.shield.socket import get_session


def room_for(user_id: int, run_id: str) -> str:
    """Sala privada de una ejecución para un usuario."""
    return f"knowledge-trace:{user_id}:{run_id}"


@Shield.register(context="Knowledge Traces Sockets")
class KnowledgeTracesEvents(WebSocket):
    """Entrega incremental de la traza al dueño de la ejecución."""

    @Sio.on("connect")
    @Shield.socket(
        name="knowledge.trace.connect",
        action="connection",
        type="socket",
        description="Establece la identidad de la conexión de trazas desde el JWT.",
    )
    async def on_connect(self, sid, environ, auth):
        await self.sio.emit(
            event="connect_info",
            data={"status": "ready"},
            room=sid,
            namespace=self.namespace,
        )

    @Sio.on("trace.subscribe")
    @Shield.socket(
        name="knowledge.trace.subscribe",
        action="subscribe",
        type="socket",
        description="Sigue las trazas efímeras del run indicado para el usuario autenticado.",
    )
    async def subscribe(self, sid, data: Any = None):
        claims = get_session(self.namespace, sid) or {}
        user_id = claims.get("id")
        run_id = normalize_trace_run_id(
            (data or {}).get("run_id") if isinstance(data, dict) else None
        )
        if not trace_enabled():
            await self._error(sid, "trace_disabled", "trace.subscribe")
            return None
        if not user_id or run_id is None:
            await self._error(sid, "invalid_request", "trace.subscribe")
            return None

        await self.enter_room(sid, room_for(int(user_id), run_id))
        await self.sio.emit(
            event="trace.subscribed",
            data={"run_id": run_id},
            room=sid,
            namespace=self.namespace,
        )
        return True

    @Channel.subscribe_to(TRACE_CHANNEL)
    async def publish(self, payload: Any):
        """Reenvía el evento solo a la sala del usuario y run que lo originó."""
        if not isinstance(payload, dict):
            return
        user_id = payload.get("user_id")
        run_id = normalize_trace_run_id(payload.get("run_id"))
        data = payload.get("data")
        if not user_id or run_id is None or not isinstance(data, dict):
            return
        await self.emit_room(
            room_for(int(user_id), run_id), "trace.event", data
        )

    async def _error(self, sid: str, code: str, name: str) -> None:
        await self.sio.emit(
            event="socket_error",
            data={"code": code, "name": name},
            room=sid,
            namespace=self.namespace,
        )
