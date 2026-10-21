"""Modelo: WorkspaceMembership.

Relación User–Workspace con rol y capacidades. Un registro único por User y
Workspace. El owner es una capacidad especial: la tiene el owner y nadie
más.
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync
from core.utils.clock import utcnow

from .constants import MEMBERSHIP_ACTIVE


class WorkspaceMembership(WorkspacesBasicBaseAsync):
    """Participación de un User en un Workspace con sus capacidades."""

    __tablename__ = "workspace_memberships"

    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    capabilities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=MEMBERSHIP_ACTIVE
    )

    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_membership_workspace_user"),
        Index("idx_memberships_user", "user_id"),
    )
