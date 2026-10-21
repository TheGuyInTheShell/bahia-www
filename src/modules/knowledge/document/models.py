"""Modelo: KnowledgeDocumentRef.

Referencia a un documento Markdown canónico del corpus global. No guarda
copia del contenido: el Markdown vive en el repositorio Git de Knowledge.
"""

from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import KnowledgeBasicBaseAsync

from .constants import INDEX_READY, SCOPE_KNOWLEDGE


class KnowledgeDocumentRef(KnowledgeBasicBaseAsync):
    """Referencia documental del corpus global."""

    __tablename__ = "knowledge_document_refs"

    scope: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SCOPE_KNOWLEDGE
    )
    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    area_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    git_repo_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    head_commit: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    index_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=INDEX_READY, index=True
    )

    __table_args__ = (
        UniqueConstraint("scope", "path", name="uq_knowledge_document_ref_path"),
        Index("idx_knowledge_document_refs_area", "area_id"),
    )
