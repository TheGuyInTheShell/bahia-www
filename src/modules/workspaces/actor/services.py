"""Service: perfil contextual del Actor.

La primera vez que un User entra a un Workspace define su Actor: título,
descripción de conocimiento y requisitos de entrada. Los ingresos siguientes
reutilizan esa definición y permiten editarla sin volver a exigirla.

El perfil es contexto para el modelo. No es identidad ni permiso: el
backend resuelve la autorización contra el User, no contra el Actor.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..authorization.services import AuthorizationService
from ..exceptions import CapabilityDeniedError
from .repository import ActorRepository
from .schemas import ActorProfileRead, ActorProfileWrite, ActorSummary


@Repositories(ActorRepository)
@Services(AuthorizationService)
class ActorService(Service):
    ActorRepository: ActorRepository
    AuthorizationService: AuthorizationService

    @injectable
    @handle_service_errors
    async def get_actor_profile(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[ActorProfileRead]:
        """Perfil contextual del User en el Workspace."""
        actor = await self.ActorRepository.get_actor_profile(
            workspace_id, user_id, db=db
        )
        if actor is None:
            return None, CapabilityDeniedError(
                "The actor profile has not been defined for this workspace."
            )
        return actor, None

    @injectable
    @handle_service_errors
    async def upsert_actor_profile(
        self,
        workspace_id: int,
        user_id: int,
        payload: ActorProfileWrite,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[ActorProfileRead]:
        """Crea o actualiza el perfil contextual del User.

        Solo el propio User edita su perfil, y solo si participa en el
        workspace.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error

        actor = await self.ActorRepository.upsert_actor_profile(
            workspace_id=workspace_id,
            user_id=user_id,
            title=payload.title,
            knowledge_description=payload.knowledge_description,
            entry_requirements=payload.entry_requirements,
            db=db,
        )
        return actor, None

    @injectable
    @handle_service_errors
    async def list_actors(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ServiceResult[list[ActorSummary]]:
        """Actors visibles para dirigir mensajes, filtrados por membresía."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        actors = await self.ActorRepository.list_actors(workspace_id, db=db)
        return actors, None
