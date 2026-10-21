"""Modelo: Message.

Mensaje dirigido entre sesiones. Se persiste antes de emitir el evento de
socket: el historial no depende de la entrega. El orden estable es
``(created_at, id)`` y la respuesta enlaza con la solicitud por
``correlation_id``.
"""

from sqlalchemy import Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync

from .constants import MESSAGE_PERSISTED, MESSAGE_REQUEST


class Message(WorkspacesBasicBaseAsync):
    """Mensaje dirigido entre dos sesiones de un Workspace."""

    __tablename__ = "messages"

    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    session_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    sender_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    sender_actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recipient_session_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recipient_actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    operation_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default=MESSAGE_REQUEST)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=MESSAGE_PERSISTED, index=True
    )

    __table_args__ = (
        Index("idx_messages_workspace_order", "workspace_id", "created_at", "id"),
        Index("idx_messages_session_order", "session_id", "created_at", "id"),
    )
