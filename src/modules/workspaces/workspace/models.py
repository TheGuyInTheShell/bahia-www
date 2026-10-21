"""Modelo: Workspace.

Un espacio de trabajo público o privado con owner, objetivos, visibilidad y
modo de acceso. Un workspace archivado queda en solo lectura: conserva Git,
historial y datos, y no se borra físicamente.

Vive en la base de Workspaces, que es independiente de la base de identidad
(usuarios, roles, permisos) y de la base de Knowledge. ``owner_user_id`` es
un identificador entero sin integridad referencial: las bases no comparten
tablas.
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync

from .constants import (
    WORKSPACE_ACCESS_READ,
    WORKSPACE_STATUS_ACTIVE,
    WORKSPACE_VISIBILITY_PUBLIC,
)


class Workspace(WorkspacesBasicBaseAsync):
    """Espacio de trabajo con owner, objetivos y política de acceso."""

    __tablename__ = "workspaces"

    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    goals: Mapped[str] = mapped_column(Text, nullable=False, default="")
    visibility: Mapped[str] = mapped_column(
        String(20), nullable=False, default=WORKSPACE_VISIBILITY_PUBLIC
    )
    access_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default=WORKSPACE_ACCESS_READ
    )
    owner_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=WORKSPACE_STATUS_ACTIVE, index=True
    )
    repo_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    access_mode_before_archive: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )

    __table_args__ = (
        Index("idx_workspaces_owner_status", "owner_user_id", "status"),
    )
