"""Modelo de la operación de commit a Knowledge.

Una operación conserva la traza completa del flujo: el contenido original, el
documento preparado por el normalizador, el destino clasificado, la decisión y
el commit final. El documento preparado sobrevive al rechazo; la aprobación
escribe exactamente ese snapshot y nunca vuelve a normalizar ni clasificar.

La columna ``snapshot`` guarda la promoción multi-documento completa —todos los
documentos preparados, sus enlaces, los estados de especialista y rectificación,
la aclaración pendiente y la decisión— sobre la misma fila única por
``(user_id, operation_id)``. Las columnas planas siguen sirviendo al flujo de un
solo documento.
"""

from sqlalchemy import Boolean, Float, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import BasicBaseAsync

from .constants import COMMIT_NEEDS_CLARIFICATION


class KnowledgeCommitOperation(BasicBaseAsync):
    """Operación de commit con su documento preparado y su estado auditable."""

    __tablename__ = "knowledge_commit_operations"

    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    operation_id: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=COMMIT_NEEDS_CLARIFICATION, index=True
    )
    needs: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    prepared_content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    document_type: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    area: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    type_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    area_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    normalized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    path: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    failure_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: Snapshot multi-documento: documentos preparados, aclaración y decisión.
    #: Las columnas planas se conservan para el flujo de un solo documento.
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "operation_id",
            name="uq_knowledge_commit_user_operation",
        ),
    )


__all__ = ["KnowledgeCommitOperation"]
