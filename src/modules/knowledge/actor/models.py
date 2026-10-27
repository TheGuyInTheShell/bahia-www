"""Modelo del perfil global de Actor para Knowledge."""

from sqlalchemy import Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import BasicBaseAsync


class KnowledgeActorProfile(BasicBaseAsync):
    """Contexto global de Knowledge asociado a un único User."""

    __tablename__ = "knowledge_actor_profiles"

    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    knowledge_description: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", name="uq_knowledge_actor_profile_user"),
    )
