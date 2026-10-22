"""Modelo: DomainManifest.

Manifiesto de dominio bah-ia v1, registrado por workspace y servido a la
extensión Gemini Web. Almacena selectores declarativos y modos de
interacción que la extensión valida y aplica en el cliente.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import Integer, String, TIMESTAMP, JSON
from sqlalchemy.orm import Mapped, mapped_column

from core.database import WorkspacesBasicBaseAsync


class DomainManifest(WorkspacesBasicBaseAsync):
    """Manifiesto de dominio publicado para un workspace y cliente web."""

    __tablename__ = "domain_manifests"

    workspace_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    client: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    manifest_id: Mapped[str] = mapped_column(String(100), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    domains: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    extension_compatibility_min: Mapped[str] = mapped_column(String(50), nullable=False)
    extension_compatibility_max_exclusive: Mapped[str] = mapped_column(
        String(50), nullable=False
    )
    selectors: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    role_values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    composer_kind: Mapped[str] = mapped_column(String(50), nullable=False)
    submit_mode: Mapped[str] = mapped_column(String(50), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(TIMESTAMP, nullable=False)
    send_control: Mapped[str | None] = mapped_column(String(512), nullable=True)
