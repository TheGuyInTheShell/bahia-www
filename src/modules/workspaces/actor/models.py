"""Modelo: ActorProfile.

Perfil contextual de un User dentro de un Workspace. Suministra contexto al
modelo —título, descripción de conocimiento y requisitos de entrada— y no
es una identidad de seguridad: nunca concede permisos.
"""

from sqlalchemy import Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync


class ActorProfile(WorkspacesBasicBaseAsync):
    """Contexto mutable de un User dentro de un Workspace."""

    __tablename__ = "actor_profiles"

    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    knowledge_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    entry_requirements: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_actor_profile_workspace_user"),
    )
