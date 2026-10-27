"""Repositorio del módulo de extensión.

Única capa que toca la base de Workspaces para el concepto DomainManifest.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import DomainManifest
from .schemas import DomainManifestRead


class ExtensionRepository(Repository):
    @injectable
    async def get_published_manifest(
        self,
        client: str,
        domain: str,
        extension_version: str,
        installed_extension_version: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[DomainManifestRead]:
        """Busca un manifiesto activo global, independiente de membresías."""
        stmt = select(DomainManifest).where(
            DomainManifest.client == client,
            DomainManifest.is_deleted.is_(False),
        )
        rows = (await db.execute(stmt.order_by(DomainManifest.id))).scalars().all()
        for row in rows:
            if domain not in (row.domains or []):
                continue
            if not _version_in_range(
                installed_extension_version or extension_version,
                row.extension_compatibility_min,
                row.extension_compatibility_max_exclusive,
            ):
                continue
            return self._to_schema(row)
        return None

    @injectable
    async def get_manifest_by_client_domain(
        self,
        client: str,
        domain: str,
        extension_version: str,
        workspace_ids: list[int],
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[DomainManifestRead]:
        """Busca un manifiesto activo para cliente/dominio/versión en los workspaces del usuario.

        Retorna el primer manifiesto compatible encontrado entre los
        workspaces en los que el User tiene membresía activa.
        """
        if not workspace_ids:
            return None

        stmt = select(DomainManifest).where(
            DomainManifest.client == client,
            DomainManifest.is_deleted.is_(False),
            DomainManifest.workspace_id.in_(workspace_ids),
        )
        rows = (await db.execute(stmt.order_by(DomainManifest.id))).scalars().all()

        for row in rows:
            # Dominio exacto dentro del array de dominios del manifiesto
            if domain not in (row.domains or []):
                continue
            # Versión de extensión dentro del rango [min, max_exclusive)
            if not _version_in_range(
                extension_version,
                row.extension_compatibility_min,
                row.extension_compatibility_max_exclusive,
            ):
                continue
            return self._to_schema(row)

        return None

    def _to_schema(self, row) -> DomainManifestRead:
        return DomainManifestRead.from_model(row)


def _version_in_range(version: str, min_ver: str, max_exclusive: str) -> bool:
    """Comprueba que min <= version < max_exclusive usando comparación de SemVer."""
    return _parse_semver(min_ver) <= _parse_semver(version) < _parse_semver(max_exclusive)


def _parse_semver(v: str) -> tuple[int, ...]:
    """Convierte una cadena SemVer en una tupla de enteros para comparación."""
    # Quitar prefijo release/build si los hay
    core = v.split("-", 1)[0].split("+", 1)[0]
    parts = core.split(".")
    return tuple(int(p) for p in parts)
