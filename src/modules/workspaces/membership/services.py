"""Service: membresías y acceso al Workspace.

Un usuario entra a un workspace público siguiendo el modo de acceso
configurado por su owner. Un workspace privado exige invitación. El reader
puede leer y participar en conversaciones, pero no obtiene edición ni
promoción.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service

from ..actor.repository import ActorRepository
from ..actor.schemas import ActorProfileWrite
from ..authorization.services import AuthorizationService
from ..capabilities import CAPABILITY_OWNER, capabilities_for_role
from ..exceptions import CapabilityDeniedError, ValidationFailedError
from ..workspace.constants import (
    WORKSPACE_ACCESS_EDIT,
    WORKSPACE_STATUS_ARCHIVED,
    WORKSPACE_VISIBILITY_PUBLIC,
)
from ..workspace.exceptions import WorkspaceArchivedError, WorkspaceNotFoundError
from ..workspace.repository import WorkspaceRepository
from .repository import MembershipRepository
from .schemas import MembershipRead, MembershipState


@Repositories(MembershipRepository, WorkspaceRepository, ActorRepository)
@Services(AuthorizationService)
class MembershipService(Service):
    MembershipRepository: MembershipRepository
    WorkspaceRepository: WorkspaceRepository
    ActorRepository: ActorRepository
    AuthorizationService: AuthorizationService

    @injectable
    @handle_service_errors
    async def join_workspace(
        self,
        workspace_id: int,
        user_id: int,
        actor_profile: ActorProfileWrite,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[MembershipRead]:
        """Entra a un workspace público.

        El modo de acceso del workspace decide la capacidad inicial: en modo
        lectura el usuario entra como reader. Un workspace archivado no
        admite nuevas entradas.
        """
        workspace = await self.WorkspaceRepository.get_workspace(workspace_id, db=db)
        if workspace is None:
            return None, WorkspaceNotFoundError()
        if workspace.visibility != WORKSPACE_VISIBILITY_PUBLIC:
            return None, CapabilityDeniedError(
                "The workspace is private and requires an invitation."
            )
        if workspace.status == WORKSPACE_STATUS_ARCHIVED:
            return None, WorkspaceArchivedError()

        existing = await self.MembershipRepository.get_membership(
            workspace_id, user_id, db=db
        )
        if existing is not None:
            actor = await self.ActorRepository.get_actor_profile(
                workspace_id, user_id, db=db
            )
            if actor is not None:
                return existing, None

        role = "editor" if workspace.access_mode == WORKSPACE_ACCESS_EDIT else "reader"
        try:
            membership = existing or await self.MembershipRepository.create_membership(
                workspace_id=workspace_id,
                user_id=user_id,
                capabilities=capabilities_for_role(role),
                auto_commit=False,
                db=db,
            )
            if membership is None:
                await self.MembershipRepository.rollback(db)
                return None, ValidationFailedError("Could not create the membership")
            actor = await self.ActorRepository.upsert_actor_profile(
                workspace_id=workspace_id,
                user_id=user_id,
                title=actor_profile.title,
                knowledge_description=actor_profile.knowledge_description,
                auto_commit=False,
                db=db,
            )
            if actor is None:
                await self.MembershipRepository.rollback(db)
                return None, ValidationFailedError("Could not create the actor profile")
            await self.MembershipRepository.commit(db)
        except Exception:
            await self.MembershipRepository.rollback(db)
            raise
        return membership, None

    @injectable
    @handle_service_errors
    async def get_membership_state(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[MembershipState]:
        """Capacidades actuales y estado del onboarding del Actor."""
        membership = await self.MembershipRepository.get_membership(
            workspace_id, user_id, db=db
        )
        if membership is None:
            return None, CapabilityDeniedError()

        actor = await self.ActorRepository.get_actor_profile(
            workspace_id, user_id, db=db
        )
        return (
            MembershipState(
                workspace_id=workspace_id,
                user_id=user_id,
                capabilities=list(membership.capabilities or []),
                role=(
                    "owner"
                    if CAPABILITY_OWNER in (membership.capabilities or [])
                    else "member"
                ),
                status=membership.status,
                actor_profile_required=actor is None,
                actor_profile=actor,
            ),
            None,
        )

    @injectable
    @handle_service_errors
    async def list_members(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[MembershipRead]]:
        """Membresías del workspace. Solo para miembros autorizados."""
        _, error = await self.AuthorizationService.resolve_capabilities(
            workspace_id, user_id, db=db
        )
        if error:
            return None, error
        members = await self.MembershipRepository.list_memberships(workspace_id, db=db)
        return members, None

    @injectable
    @handle_service_errors
    async def update_member_capabilities(
        self,
        workspace_id: int,
        user_id: int,
        membership_id: int,
        capabilities: list[str],
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[MembershipRead]:
        """Ajusta las capacidades de un miembro. Solo el owner.

        La capacidad ``owner`` es única: no se puede conceder ni quitar por
        esta vía, porque pertenece al creador del workspace.
        """
        _, error = await self.AuthorizationService.require_capability(
            workspace_id, user_id, CAPABILITY_OWNER, db=db
        )
        if error:
            return None, error

        if CAPABILITY_OWNER in capabilities:
            return None, ValidationFailedError(
                "The owner capability cannot be granted or revoked through this route."
            )

        updated = await self.MembershipRepository.update_membership_capabilities(
            membership_id, capabilities, db=db
        )
        if updated is None:
            return None, WorkspaceNotFoundError("Membership not found")
        return updated, None
