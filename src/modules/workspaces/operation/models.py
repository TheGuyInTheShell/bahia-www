"""Modelo: Operation.

Operación de negocio con estado visible y clave de idempotencia. La clave
es única por usuario: repetir la misma clave con el mismo cuerpo devuelve
el resultado guardado; con otro cuerpo es un conflicto. Nunca guarda
razonamiento del modelo.
"""

from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync

from .constants import OPERATION_ACCEPTED


class Operation(WorkspacesBasicBaseAsync):
    """Operación con estado auditable e idempotencia por usuario."""

    __tablename__ = "operations"

    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    actor_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    actor_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OPERATION_ACCEPTED, index=True
    )
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    result_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "actor_user_id", "idempotency_key", name="uq_operation_user_idempotency"
        ),
        Index("idx_operations_workspace_status", "workspace_id", "status"),
    )
