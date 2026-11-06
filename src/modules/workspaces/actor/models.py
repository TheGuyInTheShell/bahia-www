"""Modelo: ActorProfile.

Perfil contextual de un User dentro de un Workspace. Suministra contexto al
modelo —título, descripción de conocimiento y requisitos de entrada— y no
es una identidad de seguridad: nunca concede permisos.
"""

from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.database import BasicBaseAsync


class ActorProfile(BasicBaseAsync):
    """Contexto mutable de un User dentro de un Workspace."""

    __tablename__ = "actor_profiles"

    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    knowledge_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    entry_requirements: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # Un User puede tener varios Actors dentro de un mismo Workspace: cada
    # conversacion selecciona el Actor contextual. No hay restriccion unica
    # por (workspace_id, user_id); los Actor conservan su id estable.
    __table_args__ = ()
