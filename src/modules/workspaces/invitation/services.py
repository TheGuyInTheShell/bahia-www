"""Service: invitaciones a un Workspace privado.

Una invitación es un recurso de un solo canje: el token vence, se revoca y
se canjea una sola vez. Solo se persiste su hash. El canje es atómico: crea
la membresía y marca la invitación como consumida en la misma transacción.

Los errores de canje no revelan quién usó el token: quien llega tarde ve el
mismo conflicto que quien llega con un token inválido.
"""

import hashlib
import secrets
from datetime import datetime

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.exceptions import ServiceResult, handle_service_errors
from core.lib.decorators.injectable import injectable
from core.lib.decorators.repositories import Repositories
from core.lib.decorators.services import Services
from core.lib.register.service import Service
from core.utils.clock import utcnow

from ..authorization.services import AuthorizationService
from ..actor.repository import ActorRepository
from ..actor.schemas import ActorProfileWrite
from ..capabilities import CAPABILITY_OWNER, capabilities_for_role
from ..exceptions import ValidationFailedError
from ..membership.repository import MembershipRepository
from ..workspace.exceptions import WorkspaceNotFoundError
from ..workspace.repository import WorkspaceRepository
from .exceptions import (
    InvitationAlreadyRedeemedError,
    InvitationError,
    InvitationExpiredError,
    InvitationRevokedError,
)
from .repository import InvitationRepository
from .schemas import InvitationCreated, InvitationRead


def hash_token(token: str) -> str:
    """Hash del token de invitación. Solo el hash se persiste."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@Repositories(
    InvitationRepository, MembershipRepository, WorkspaceRepository, ActorRepository
)
@Services(AuthorizationService)
class InvitationService(Service):
    InvitationRepository: InvitationRepository
    MembershipRepository: MembershipRepository
    WorkspaceRepository: WorkspaceRepository
    ActorRepository: ActorRepository
    AuthorizationService: AuthorizationService

    @injectable
    @handle_service_errors
    async def create_invitation(
        self,
        workspace_id: int,
        user_id: int,
        expires_at: datetime,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[InvitationCreated]:
        """Crea una invitación de un solo canje. Solo el owner.

        El token plano se devuelve una única vez: después solo existe su
        hash.
        """
        _, error = await self.AuthorizationService.require_capability(
            workspace_id, user_id, CAPABILITY_OWNER, db=db
        )
        if error:
            return None, error

        if expires_at <= utcnow():
            return None, ValidationFailedError("The invitation must expire in the future")

        token = secrets.token_urlsafe(32)
        invitation = await self.InvitationRepository.create_invitation(
            workspace_id=workspace_id,
            token_hash=hash_token(token),
            expires_at=expires_at,
            created_by_user_id=user_id,
            db=db,
        )
        return InvitationCreated(**invitation.model_dump(), token=token), None

    @injectable
    @handle_service_errors
    async def redeem_invitation(
        self,
        token: str,
        user_id: int,
        actor_profile: ActorProfileWrite,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult:
        """Canjea una invitación y crea la membresía.

        El canje es atómico y de un solo uso. Si la invitación no existe, está
        vencida, revocada o ya se canjeó, no se crea membresía.
        """
        if not token:
            return None, InvitationError()

        invitation = await self.InvitationRepository.get_invitation_by_hash(
            hash_token(token), db=db
        )
        if invitation is None:
            return None, InvitationError()
        if invitation.revoked_at is not None:
            return None, InvitationRevokedError()
        if invitation.redeemed_at is not None:
            return None, InvitationAlreadyRedeemedError()
        if invitation.expires_at <= utcnow():
            return None, InvitationExpiredError()

        workspace = await self.WorkspaceRepository.get_workspace(
            invitation.workspace_id, db=db
        )
        if workspace is None:
            return None, WorkspaceNotFoundError()

        claimed = await self.InvitationRepository.claim_invitation(
            invitation.id, user_id, db=db
        )
        if not claimed:
            return None, InvitationAlreadyRedeemedError()

        role = "editor" if workspace.access_mode == "edit" else "reader"
        try:
            membership = await self.MembershipRepository.create_membership(
                workspace_id=workspace.id,
                user_id=user_id,
                capabilities=capabilities_for_role(role),
                auto_commit=False,
                db=db,
            )
            if membership is None:
                await self.InvitationRepository.rollback(db)
                return None, ValidationFailedError("Could not create the membership")
            actor = await self.ActorRepository.upsert_actor_profile(
                workspace_id=workspace.id,
                user_id=user_id,
                title=actor_profile.title,
                knowledge_description=actor_profile.knowledge_description,
                auto_commit=False,
                db=db,
            )
            if actor is None:
                await self.InvitationRepository.rollback(db)
                return None, ValidationFailedError("Could not create the actor profile")
            await self.InvitationRepository.commit(db)
        except Exception:
            await self.InvitationRepository.rollback(db)
            raise
        return membership, None

    @injectable
    @handle_service_errors
    async def revoke_invitation(
        self,
        workspace_id: int,
        user_id: int,
        invitation_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[InvitationRead]:
        """Revoca una invitación no canjeada. Solo el owner."""
        _, error = await self.AuthorizationService.require_capability(
            workspace_id, user_id, CAPABILITY_OWNER, db=db
        )
        if error:
            return None, error

        revoked = await self.InvitationRepository.revoke_invitation(
            invitation_id, db=db
        )
        if revoked is None:
            return None, WorkspaceNotFoundError("Invitation not found")
        return revoked, None

    @injectable
    @handle_service_errors
    async def list_invitations(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> ServiceResult[list[InvitationRead]]:
        """Invitaciones del workspace. Solo el owner."""
        _, error = await self.AuthorizationService.require_capability(
            workspace_id, user_id, CAPABILITY_OWNER, db=db
        )
        if error:
            return None, error
        invitations = await self.InvitationRepository.list_invitations(
            workspace_id, db=db
        )
        return invitations, None
