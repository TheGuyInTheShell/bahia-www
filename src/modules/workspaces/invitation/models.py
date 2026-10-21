"""Modelo: Invitation.

Invitación privada de un solo canje. Solo se guarda el hash del token: el
token plano se muestra una vez y no vuelve a persistirse. El canje es
atómico y terminal.
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync


class Invitation(WorkspacesBasicBaseAsync):
    """Invitación de acceso a un Workspace privado."""

    __tablename__ = "invitations"

    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    redeemed_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        Index("idx_invitations_workspace_state", "workspace_id", "revoked_at"),
    )
