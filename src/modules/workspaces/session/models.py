"""Modelo: ChatSession.

Conversación lógica e independiente dentro de un Workspace. Cada sesión
selecciona un Actor contextual del User; el estado interno de un grafo no se
comparte entre sesiones.
"""

from sqlalchemy import Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync

from .constants import SESSION_ACTIVE, SESSION_KIND_USER


class ChatSession(WorkspacesBasicBaseAsync):
    """Sesión de chat independiente dentro de un Workspace."""

    __tablename__ = "chat_sessions"

    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    actor_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default=SESSION_KIND_USER)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=SESSION_ACTIVE)

    __table_args__ = (
        Index("idx_chat_sessions_workspace_owner", "workspace_id", "owner_user_id"),
    )
