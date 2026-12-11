from sqlalchemy import ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from core.database import RelationBaseAsync


class RoleKnowledgeArea(RelationBaseAsync):
    __tablename__ = "role_knowledge_areas"

    role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    area_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("knowledge_areas.id", ondelete="CASCADE"), primary_key=True
    )
