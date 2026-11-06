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
    MESSAGE_EVENTS,
    WORKSPACE_EVENTS_CHANNEL,
    publish_workspace_event,
    room_for,
    session_room_for,
)
from src.modules.workspaces.membership.services import MembershipService
from src.modules.workspaces.session.services import SessionService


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

    @Sio.on("session.subscribe")
    @Shield.socket(
        name="workspaces.session.subscribe",
        action="subscribe",
        type="socket",
        description="Entra a la sala privada de una sesión propia.",
    )
    async def subscribe_session(self, sid, data: Any = None):
        claims = get_session(self.namespace, sid) or {}
        user_id = claims.get("id")
        payload = data or {}
        workspace_id = payload.get("workspace_id")
        session_id = payload.get("session_id")

        if not user_id or not workspace_id or not session_id:
            await self.sio.emit(
                event="socket_error",
                data={"code": "invalid_request", "name": "session.subscribe"},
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
                data={"code": "forbidden", "name": "session.subscribe"},
                room=sid,
                namespace=self.namespace,
            )
            return None
        if getattr(state, "actor_profile_required", False):
            await self.sio.emit(
                event="socket_error",
                data={"code": "actor_profile_required", "name": "session.subscribe"},
                room=sid,
                namespace=self.namespace,
            )
            return None

        session_service = resolve(SessionService)
        session, error = await session_service.require_participant_session(
            int(workspace_id), int(user_id), int(session_id)
        )
        if error or session is None:
            await self.sio.emit(
                event="socket_error",
                data={"code": "forbidden", "name": "session.subscribe"},
                room=sid,
                namespace=self.namespace,
            )
            return None

        await self.enter_room(sid, session_room_for(int(session_id)))
        await self.sio.emit(
            event="session.subscribed",
            data={"session_id": int(session_id)},
            room=sid,
            namespace=self.namespace,
        )
        return True

    @Channel.subscribe_to(WORKSPACE_EVENTS_CHANNEL)
    async def publish(self, payload: Any):
        """Reenvía los eventos ya persistidos a la sala adecuada."""
        if not isinstance(payload, dict):
            return
        event = payload.get("event")
        workspace_id = payload.get("workspace_id")
        data = payload.get("data", {})
        if not event or not workspace_id:
            return

        if event in MESSAGE_EVENTS:
            session_id = data.get("session_id")
            recipient_session_id = data.get("recipient_session_id")
            if not session_id or not recipient_session_id:
                return
            await self.emit_room(session_room_for(int(session_id)), event, data)
            if int(recipient_session_id) != int(session_id):
                await self.emit_room(
                    session_room_for(int(recipient_session_id)), event, data
                )
            return

        await self.emit_room(room_for(int(workspace_id)), event, data)
