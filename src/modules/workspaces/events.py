"""Publicación de eventos de notificación del workspace.

Socket.IO es un canal de notificación, no la fuente canónica: la base de
datos y Git lo son. Por eso un evento se publica **después** de persistir
el mensaje, y un cliente que se desconecte recupera el estado por HTTP.

El canal transporta tres cosas: el nombre del evento, el workspace al que
pertenece y la carga útil.
"""

from typing import Any

from core.events import ChannelEvent

# Canal donde se publican los eventos de workspace.
WORKSPACE_EVENTS_CHANNEL = "workspace:events"

# Eventos del contrato.
EVENT_WORKSPACE_JOINED = "workspace.joined"
EVENT_WORKSPACE_ARCHIVED = "workspace.archived"
EVENT_MESSAGE_CREATED = "message.created"
EVENT_MESSAGE_UPDATED = "message.updated"
EVENT_MESSAGE_COMPLETED = "message.completed"
EVENT_OPERATION_UPDATED = "operation.updated"
EVENT_DOCUMENT_INDEX_STATUS = "document.index_status"

# Eventos cuyo cuerpo solo pueden recibir las sesiones participantes.
MESSAGE_EVENTS = frozenset(
    {EVENT_MESSAGE_CREATED, EVENT_MESSAGE_UPDATED, EVENT_MESSAGE_COMPLETED}
)


def publish_workspace_event(event: str, workspace_id: int, data: dict[str, Any]) -> None:
    """Publica un evento de notificación para un workspace.

    La publicación no es una entrega con acuse: si nadie está conectado,
    el evento se pierde y el estado sigue disponible por HTTP.
    """
    ChannelEvent().emit_to(WORKSPACE_EVENTS_CHANNEL).run(
        {
            "event": event,
            "workspace_id": workspace_id,
            "data": data,
        }
    )


def room_for(workspace_id: int) -> str:
    """Nombre de la sala de un workspace."""
    return f"workspace:{workspace_id}"


def session_room_for(session_id: int) -> str:
    """Nombre de la sala privada de una sesión."""
    return f"session:{session_id}"
