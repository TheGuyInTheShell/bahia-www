"""Socket.IO del workspace.

Canal de notificación: el servidor persiste antes de emitir, y el
historial por HTTP es la fuente canónica. Una emisión fallida no deshace
el mensaje: al reconectar, el cliente recupera el estado por cursor.

La room se autoriza al entrar: el servidor comprueba la membresía del
usuario en el workspace e ignora cualquier sala no autorizada.
"""

from typing import Any

from core.lib.decorators.events import Channel
from core.lib.decorators.ws import Sio
from core.lib.register.container import resolve
from core.lib.register.websocket import WebSocket
from core.security.shield import Shield
from core.security.shield.socket import get_session

from src.modules.workspaces.events import (
    EVENT_WORKSPACE_JOINED,
    WORKSPACE_EVENTS_CHANNEL,
    publish_workspace_event,
    room_for,
)
from src.modules.workspaces.membership.services import MembershipService


@Shield.register(context="Workspaces Sockets")
class WorkspacesEvents(WebSocket):
    """Eventos de socket del workspace."""

    @Sio.on("connect")
    @Shield.socket(
        name="workspaces.connect",
        action="connection",
        type="socket",
        description="Establece la identidad de la conexión a partir del JWT.",
    )
    async def on_connect(self, sid, environ, auth):
        """El handshake exige un JWT válido: sin identidad no hay conexión."""
        await self.sio.emit(
            event="connect_info",
            data={"status": "ready"},
            room=sid,
            namespace=self.namespace,
        )

    @Sio.on("workspace.join")
    @Shield.socket(
        name="workspaces.workspace.join",
        action="subscribe",
        type="socket",
        description="Entra a la sala de un workspace tras verificar la membresía.",
    )
    async def join_workspace(self, sid, data: Any = None):
        """Entra a la sala del workspace si el usuario participa en él."""
        claims = get_session(self.namespace, sid) or {}
        user_id = claims.get("id")
        workspace_id = (data or {}).get("workspace_id")

        if not user_id or not workspace_id:
            await self.sio.emit(
                event="socket_error",
                data={"code": "invalid_request", "name": "workspace.join"},
                room=sid,
                namespace=self.namespace,
            )
            return None

        membership_service = resolve(MembershipService)
        state, error = await membership_service.get_membership_state(
            int(workspace_id), int(user_id)
        )
        if error or state is None:
            await self.sio.emit(
                event="socket_error",
                data={"code": "forbidden", "name": "workspace.join"},
                room=sid,
                namespace=self.namespace,
            )
            return None
        if state.actor_profile_required:
            await self.sio.emit(
                event="socket_error",
                data={"code": "actor_profile_required", "name": "workspace.join"},
                room=sid,
                namespace=self.namespace,
            )
            return None

        await self.enter_room(sid, room_for(int(workspace_id)))
        await self.sio.emit(
            event=EVENT_WORKSPACE_JOINED,
            data={
                "workspace_id": int(workspace_id),
                "membership_id": state.user_id,
                "capabilities": state.capabilities,
                "actor_profile_required": state.actor_profile_required,
            },
            room=sid,
            namespace=self.namespace,
        )
        return True

    @Channel.subscribe_to(WORKSPACE_EVENTS_CHANNEL)
    async def publish(self, payload: Any):
        """Reenvía al room del workspace los eventos ya persistidos."""
        if not isinstance(payload, dict):
            return
        event = payload.get("event")
        workspace_id = payload.get("workspace_id")
        data = payload.get("data", {})
        if not event or not workspace_id:
            return
        await self.emit_room(room_for(int(workspace_id)), event, data)
