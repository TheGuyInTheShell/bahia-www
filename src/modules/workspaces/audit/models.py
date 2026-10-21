"""Modelo: AuditEvent.

Registro append-only de decisiones y mutaciones. Guarda usuario, Actor,
sesión, workspace, operación, origen, revisión y resultado. Nunca guarda
razonamiento oculto del modelo ni secretos: los metadatos se redactan antes
de persistirse.
"""

from sqlalchemy import Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync


class AuditEvent(WorkspacesBasicBaseAsync):
    """Entrada de auditoría de una decisión o mutación."""

    __tablename__ = "audit_events"

    operation_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    workspace_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    session_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    actor_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    reason_codes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    metadata_redacted: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    __table_args__ = (
        Index("idx_audit_events_workspace_created", "workspace_id", "created_at"),
    )
