"""Service: perfil contextual del Actor.

La primera vez que un User entra a un Workspace define su Actor: título,
descripción de conocimiento y requisitos de entrada. Los ingresos siguientes
reutilizan esa definición y permiten editarla sin volver a exigirla.

El perfil es contexto para el modelo. No es identidad ni permiso: el
backend resuelve la autorización contra el User, no contra el Actor.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..authorization.services import AuthorizationService
from ..exceptions import (
    ActorProfileRequiredError,
    CapabilityDeniedError,
)
from .exceptions import ActorProfileNotFoundError
from .repository import ActorRepository
from .schemas import ActorProfileRead, ActorProfileUpdate, ActorProfileWrite, ActorSummary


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
        db: AsyncSession = Depends(get_async_db),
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
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[ActorProfileRead]:
        """Crea o actualiza el perfil contextual del User.

        Solo el propio User edita su perfil, y solo si participa en el
        workspace.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, require_actor=False, db=db
        )
        if error:
            return None, error

        actor = await self.ActorRepository.upsert_actor_profile(
            workspace_id=workspace_id,
            user_id=user_id,
            title=payload.title,
            knowledge_description=payload.knowledge_description,
            db=db,
        )
        if actor is None:
            return None, ActorProfileNotFoundError()
        return actor, None

    @injectable
    @handle_service_errors
    async def create_actor_profile(
        self,
        workspace_id: int,
        user_id: int,
        payload: ActorProfileWrite,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[ActorProfileRead]:
        """Crea un Actor nuevo para el User autenticado en el Workspace.

        Un User puede tener varios Actors en un mismo Workspace: cada Actor
        es una definicion contextual independiente y la creacion nunca
        reutiliza ni sobreescribe perfiles existentes.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, require_actor=False, db=db
        )
        if error:
            return None, error

        actor = await self.ActorRepository.create_actor_profile(
            workspace_id=workspace_id,
            user_id=user_id,
            title=payload.title,
            knowledge_description=payload.knowledge_description,
            db=db,
        )
        return actor, None

    @injectable
    @handle_service_errors
    async def list_own_actors(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[ActorProfileRead]]:
        """Lista los perfiles completos de Actor del User en el Workspace."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, require_actor=False, db=db
        )
        if error:
            return None, error
        actors = await self.ActorRepository.list_actor_profiles_by_user(
            workspace_id, user_id, db=db
        )
        return actors, None

    @injectable
    @handle_service_errors
    async def update_actor_profile(
        self,
        actor_profile_id: int,
        user_id: int,
        workspace_id: int,
        payload: ActorProfileUpdate,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[ActorProfileRead]:
        """Actualiza un Actor solo cuando el User autenticado es el dueño.

        La pertenencia actual al Workspace se comprueba antes de resolver la
        propiedad del Actor: perder la membresía retira el acceso aunque el
        Actor siga existiendo.
        """
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, require_actor=False, db=db
        )
        if error:
            return None, error

        _, error = await self.AuthorizationService.require_actor_ownership(
            actor_profile_id, user_id, workspace_id, db=db
        )
        if error:
            return None, error

        updated = await self.ActorRepository.update_actor_profile(
            actor_profile_id=actor_profile_id,
            title=payload.title,
            knowledge_description=payload.knowledge_description,
            db=db,
        )
        if updated is None:
            return None, ActorProfileNotFoundError()
        return updated, None

    @injectable
    @handle_service_errors
    async def delete_actor_profile(
        self,
        actor_profile_id: int,
        user_id: int,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[bool]:
        """Borra lógicamente un Actor propio sin perder el historial."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, require_actor=False, db=db
        )
        if error:
            return None, error

        _, error = await self.AuthorizationService.require_actor_ownership(
            actor_profile_id, user_id, workspace_id, db=db
        )
        if error:
            return None, error

        deleted = await self.ActorRepository.delete_actor_profile(
            actor_profile_id=actor_profile_id, db=db
        )
        if deleted is None:
            return None, ActorProfileNotFoundError()
        return True, None

    @injectable
    @handle_service_errors
    async def list_actors(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[ActorSummary]]:
        """Actors visibles para dirigir mensajes, filtrados por membresía."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        actors = await self.ActorRepository.list_actors(workspace_id, db=db)
        return actors, None
