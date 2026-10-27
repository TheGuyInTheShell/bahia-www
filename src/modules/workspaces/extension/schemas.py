"""Schemas del módulo de extensión."""

from datetime import datetime
from typing import Any, Set

from pydantic import BaseModel, Field


class Selectors(BaseModel):
    """Selectores CSS declarativos del manifiesto."""

    message_container: str = Field(min_length=1, max_length=512)
    message_body: str = Field(min_length=1, max_length=512)
    message_role: str = Field(min_length=1, max_length=512)
    composer: str = Field(min_length=1, max_length=512)
    send_control: str | None = Field(default=None, max_length=512)


class RoleValues(BaseModel):
    """Valores DOM para normalizar el rol de un turno."""

    user: Set[str] = Field(min_length=1)
    assistant: Set[str] = Field(min_length=1)


class ExtensionCompatibility(BaseModel):
    """Rango de versiones de extensión compatibles."""

    min: str
    max_exclusive: str


class DomainManifestRead(BaseModel):
    """Manifiesto de dominio tal como lo devuelve la API (valida contra domain-manifest-v1.schema.json)."""

    manifest_id: str
    schema_version: int
    version: str
    client: str
    domains: list[str]
    extension_compatibility: ExtensionCompatibility
    selectors: Selectors
    role_values: RoleValues
    composer_kind: str
    submit_mode: str
    issued_at: datetime

    @classmethod
    def from_model(cls, row) -> "DomainManifestRead":
        return cls(
            manifest_id=row.manifest_id,
            schema_version=row.schema_version,
            version=row.version,
            client=row.client,
            domains=list(row.domains or []),
            extension_compatibility=ExtensionCompatibility(
                min=row.extension_compatibility_min,
                max_exclusive=row.extension_compatibility_max_exclusive,
            ),
            selectors=Selectors(
                message_container=row.selectors["message_container"],
                message_body=row.selectors["message_body"],
                message_role=row.selectors["message_role"],
                composer=row.selectors["composer"],
                send_control=row.selectors.get("send_control"),
            ),
            role_values=RoleValues(
                user=list(row.role_values.get("user", [])),
                assistant=list(row.role_values.get("assistant", [])),
            ),
            composer_kind=row.composer_kind,
            submit_mode=row.submit_mode,
            issued_at=row.issued_at,
        )


class DomainManifestQuery(BaseModel):
    """Parámetros de consulta para obtener un manifiesto de dominio."""

    client: str
    domain: str
    extension_version: str
