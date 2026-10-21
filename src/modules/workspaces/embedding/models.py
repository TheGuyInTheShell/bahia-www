"""Modelo: Embedding.

Vector de un fragmento de un documento del Workspace. Es un índice
derivado: un cambio en el documento invalida las versiones anteriores. Un
fallo de indexación nunca revierte un commit: deja el documento committed y
el índice en estado ``stale``.
"""

from sqlalchemy import Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync

from .constants import EMBEDDING_READY


class Embedding(WorkspacesBasicBaseAsync):
    """Vector de un fragmento indexado de un documento del Workspace."""

    __tablename__ = "embeddings"

    document_ref_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    chunk_id: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=EMBEDDING_READY)

    __table_args__ = (
        UniqueConstraint(
            "document_ref_id", "chunk_id", "model_id", "model_version",
            name="uq_embedding_document_chunk_model",
        ),
    )
