"""Modelo: DocumentRef.

Referencia a un documento Markdown canónico del Workspace. No guarda copia
del contenido: el Markdown vive en Git y este registro apunta a ruta
normalizada, commit vigente, hash de contenido y estado del índice.
"""

from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync

from .constants import INDEX_READY, SCOPE_WORKSPACE


class DocumentRef(WorkspacesBasicBaseAsync):
    """Referencia documental del corpus de un Workspace."""

    __tablename__ = "document_refs"

    scope: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SCOPE_WORKSPACE
    )
    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    area_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    git_repo_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    head_commit: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    index_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=INDEX_READY, index=True
    )

    __table_args__ = (
        UniqueConstraint(
            "scope", "workspace_id", "path", name="uq_document_ref_scope_workspace_path"
        ),
        Index("idx_document_refs_workspace", "workspace_id"),
    )
