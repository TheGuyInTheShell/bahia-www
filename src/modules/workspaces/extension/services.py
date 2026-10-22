"""Service: manifiestos de dominio para la extensión Gemini Web.

Valida la autenticación y la membresía del workspace antes de servir un
manifiesto. Toda la lógica de negocio vive aquí; el repositorio solo
consulta la base de datos.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..membership.repository import MembershipRepository
from .exceptions import ManifestNotFoundError
from .repository import ExtensionRepository
from .schemas import DomainManifestRead, DomainManifestQuery


@Repositories(ExtensionRepository, MembershipRepository)
class ExtensionService(Service):
    ExtensionRepository: ExtensionRepository
    MembershipRepository: MembershipRepository

    @injectable
    @handle_service_errors
    async def get_manifest(
        self,
        query: DomainManifestQuery,
        user_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[DomainManifestRead]:
        """Obtiene el manifiesto de dominio para el cliente/dominio/versión solicitados.

        Requiere que el User autenticado tenga membresía activa en al menos
        un workspace que tenga registrado un manifiesto compatible.
        """
        # Workspaces donde el usuario tiene membresía activa
        workspace_ids = await self.MembershipRepository.list_workspace_ids_for_user(
            user_id, db=db
        )
        if not workspace_ids:
            return None, ManifestNotFoundError()

        manifest = await self.ExtensionRepository.get_manifest_by_client_domain(
            client=query.client,
            domain=query.domain,
            extension_version=query.extension_version,
            workspace_ids=workspace_ids,
            db=db,
        )
        if manifest is None:
            return None, ManifestNotFoundError()

        return manifest, None
