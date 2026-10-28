"""Índice de commits del corpus canónico.

Cada commit Git exitoso produce exactamente dos registros derivados —``memo``
y ``diff``— en tablas separadas del índice Markdown. Estos registros no se
escriben en el repositorio Git: son proyecciones reconstruibles desde el
historial y nunca generan commits recursivos.
"""

from sqlalchemy import JSON, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import BasicBaseAsync

from ..constants import INDEX_READY


class CommitIndexRecord(BasicBaseAsync):
    """Manifiesto virtual ``memo`` o ``diff`` de un commit.

    La unicidad es ``(repo_ref, commit_sha, kind)``: el mismo SHA puede
    existir en Knowledge y en otro Workspace sin colisionar.
    """

    __tablename__ = "commit_index_records"

    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    repo_ref: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    categories: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    areas: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    paths: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    author_user_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    actor_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    index_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=INDEX_READY
    )

    __table_args__ = (
        UniqueConstraint(
            "repo_ref",
            "commit_sha",
            "kind",
            name="uq_commit_index_repo_sha_kind",
        ),
    )


class CommitIndexEmbedding(BasicBaseAsync):
    """Vector de un fragmento de un registro ``memo`` o ``diff``."""

    __tablename__ = "commit_index_embeddings"

    record_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    chunk_id: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=INDEX_READY)

    __table_args__ = (
        UniqueConstraint(
            "record_id",
            "chunk_id",
            "model_id",
            "model_version",
            name="uq_commit_index_embedding_chunk_model",
        ),
    )


__all__ = [
    "CommitIndexEmbedding",
    "CommitIndexRecord",
]
