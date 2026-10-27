"""Service: autorización centrada en el User.

La identidad y las capacidades pertenecen al **User autenticado**. El Actor
aporta contexto al modelo y nunca concede permisos: su descripción no
cambia el resultado de ninguna comprobación, y un Actor que pertenece a otro
User o a otro Workspace se rechaza como suplantación.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.register.service import Service

from ..capabilities import has_capability
from ..membership.repository import MembershipRepository
from ..membership.schemas import MembershipRead
from ..actor.repository import ActorRepository
from ..actor.schemas import ActorProfileRead
from ..workspace.constants import WORKSPACE_STATUS_ARCHIVED
from ..workspace.exceptions import WorkspaceArchivedError, WorkspaceNotFoundError
from ..workspace.repository import WorkspaceRepository
from ..workspace.schemas import WorkspaceRead
from .exceptions import ActorImpersonationError
from ..exceptions import ActorProfileRequiredError, CapabilityDeniedError


@Repositories(MembershipRepository, ActorRepository, WorkspaceRepository)
class AuthorizationService(Service):
    MembershipRepository: MembershipRepository
    ActorRepository: ActorRepository
    WorkspaceRepository: WorkspaceRepository

    @injectable
    @handle_service_errors
    async def resolve_capabilities(
        self,
        workspace_id: int,
        user_id: int,
        require_actor: bool = True,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[str]]:
        """Capacidades del User en el Workspace.

        Sin membresía no hay capacidades: un usuario que no participa no
        puede leer, editar ni promover.
        """
        membership = await self.MembershipRepository.get_membership(
            workspace_id, user_id, db=db
        )
        if membership is None:
            return None, CapabilityDeniedError()
        if require_actor:
            actor = await self.ActorRepository.get_actor_profile(
                workspace_id, user_id, db=db
            )
            if actor is None:
                return None, ActorProfileRequiredError()
        return list(membership.capabilities or []), None

    @injectable
    @handle_service_errors
    async def require_capability(
        self,
        workspace_id: int,
        user_id: int,
        capability: str,
        require_actor: bool = True,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[MembershipRead]:
        """Comprueba una capacidad del User en el Workspace.

        La comprobación se hace contra el contexto autenticado, nunca contra
        lo que el modelo o el Actor declaran.
        """
        membership = await self.MembershipRepository.get_membership(
            workspace_id, user_id, db=db
        )
        if membership is None:
            return None, CapabilityDeniedError()
        if require_actor:
            actor = await self.ActorRepository.get_actor_profile(
                workspace_id, user_id, db=db
            )
            if actor is None:
                return None, ActorProfileRequiredError()
        if not has_capability(membership.capabilities, capability):
            return None, CapabilityDeniedError()
        return membership, None

    @injectable
    @handle_service_errors
    async def require_actor_ownership(
        self,
        actor_profile_id: int,
        user_id: int,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[ActorProfileRead]:
        """Verifica que el Actor pertenece al User autenticado.

        Un Actor de otra cuenta o de otro Workspace es suplantación y se
        rechaza sin revelar nada del recurso ajeno.
        """
        actor = await self.ActorRepository.get_actor_profile_by_id(
            actor_profile_id, db=db
        )
        if actor is None:
            return None, ActorImpersonationError()
        if actor.user_id != user_id or actor.workspace_id != workspace_id:
            return None, ActorImpersonationError()
        return actor, None

    @injectable
    @handle_service_errors
    async def get_workspace(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[WorkspaceRead]:
        """Workspace visible. Un workspace archivado sigue siendo legible."""
        workspace = await self.WorkspaceRepository.get_workspace(workspace_id, db=db)
        if workspace is None:
            return None, WorkspaceNotFoundError()
        return workspace, None

    @injectable
    @handle_service_errors
    async def require_writable_workspace(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[WorkspaceRead]:
        """Workspace abierto a escritura. Archivado significa solo lectura."""
        workspace = await self.WorkspaceRepository.get_workspace(workspace_id, db=db)
        if workspace is None:
            return None, WorkspaceNotFoundError()
        if workspace.status == WORKSPACE_STATUS_ARCHIVED:
            return None, WorkspaceArchivedError()
        return workspace, None
