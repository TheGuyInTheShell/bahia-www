from typing import Any
from sqlalchemy import Boolean, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from core.database import BasicBaseAsync


class PlatformManifest(BasicBaseAsync):
    __tablename__ = "platform_manifests"
    manifest_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[int] = mapped_column(nullable=False)
    __table_args__ = (UniqueConstraint("manifest_id", "version", name="uq_platform_manifest_version"),)
