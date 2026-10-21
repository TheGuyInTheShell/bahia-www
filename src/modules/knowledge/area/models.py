"""Modelo: KnowledgeArea.

Área semántica del corpus global. Su ``index.md`` define el alcance: el
backend compara la propuesta con esa descripción y deniega la promoción si
no hay correlación. Solo la administración del backend crea o edita áreas.

Vive en la base de Knowledge, que no comparte tablas, credenciales ni sesión
con la base de Workspaces ni con la base de identidad.
"""

from sqlalchemy import Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.database import KnowledgeBasicBaseAsync

from .constants import AREA_ACTIVE


class KnowledgeArea(KnowledgeBasicBaseAsync):
    """Área de conocimiento con índice de alcance propio."""

    __tablename__ = "knowledge_areas"

    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    index_path: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=AREA_ACTIVE)

    __table_args__ = (
        Index("idx_knowledge_areas_status", "status"),
    )
