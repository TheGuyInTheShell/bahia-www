"""Modelo: KnowledgeRelation.

Procedencia y derivación entre documentos. No reemplaza el historial de
Git: lo referencia. Una promoción conserva aquí el workspace, el documento
y el commit de origen.
"""

from sqlalchemy import Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from core.database import KnowledgeBasicBaseAsync


class KnowledgeRelation(KnowledgeBasicBaseAsync):
    """Relación de procedencia entre documentos del corpus global."""

    __tablename__ = "knowledge_relations"

    from_document_ref_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    to_document_ref_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    relation_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        Index("idx_knowledge_relations_from", "from_document_ref_id"),
        Index("idx_knowledge_relations_to", "to_document_ref_id"),
    )
