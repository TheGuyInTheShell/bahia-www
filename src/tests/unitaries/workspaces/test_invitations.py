"""Invitaciones a un workspace privado.

El token es de un solo canje, vence, se revoca y nunca se persiste en
claro. Los errores de canje no revelan quién usó el token.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from src.modules.workspaces.authorization.services import AuthorizationService
from src.modules.workspaces.actor.schemas import ActorProfileWrite
from src.modules.workspaces.capabilities import CAPABILITY_OWNER
from src.modules.workspaces.exceptions import CapabilityDeniedError
from src.modules.workspaces.invitation.exceptions import (
    InvitationAlreadyRedeemedError,
    InvitationError,
    InvitationExpiredError,
    InvitationRevokedError,
)
from src.modules.workspaces.invitation.schemas import InvitationRead
from src.modules.workspaces.invitation.services import InvitationService, hash_token
from src.modules.workspaces.membership.schemas import MembershipRead
from src.modules.workspaces.workspace.schemas import WorkspaceRead

OWNER_USER = 1
REDEEMER_USER = 2
WORKSPACE_ID = 7


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def invitation(
    expires_in_seconds: int = 3600,
    revoked: bool = False,
    redeemed: bool = False,
) -> InvitationRead:
    now = _utcnow()
    return InvitationRead(
        id=42,
        workspace_id=WORKSPACE_ID,
        expires_at=now + timedelta(seconds=expires_in_seconds),
        revoked_at=now if revoked else None,
        redeemed_at=now if redeemed else None,
        created_by_user_id=OWNER_USER,
        status="active",
    )


def workspace() -> WorkspaceRead:
    return WorkspaceRead(
        id=WORKSPACE_ID,
        uid="ws-uid",
        slug="privado",
        title="Privado",
        description="",
        goals="",
        visibility="private",
        access_mode="read",
        owner_user_id=OWNER_USER,
        status="active",
        repo_ref="workspace/privado",
    )


def actor_profile() -> ActorProfileWrite:
    return ActorProfileWrite(
        title="Analista",
        knowledge_description="Conoce el dominio de operaciones.",
    )


def build_service() -> InvitationService:
    service = InvitationService()
    service.InvitationRepository = AsyncMock()
    service.MembershipRepository = AsyncMock()
    service.ActorRepository = AsyncMock()
    service.WorkspaceRepository = AsyncMock()
    service.AuthorizationService = AsyncMock()
    service.AuthorizationService.require_capability = AsyncMock(
        return_value=(None, None)
    )
    return service


class TestTokenStorage:
    def test_only_the_hash_is_persisted(self):
        token = "token-plano-de-prueba"
        digest = hash_token(token)

        assert digest != token
        assert len(digest) == 64
        assert hash_token(token) == digest

    def test_different_tokens_have_different_hashes(self):
        assert hash_token("uno") != hash_token("dos")


class TestCreateInvitation:
    @pytest.mark.asyncio
    async def test_owner_creates_invitation_and_sees_the_token_once(self):
        service = build_service()
        service.InvitationRepository.create_invitation = AsyncMock(
            return_value=invitation()
        )

        result, error = await service.create_invitation(
            WORKSPACE_ID, OWNER_USER, _utcnow() + timedelta(hours=1), db=AsyncMock()
        )

        assert error is None
        assert result.token
        stored_hash = service.InvitationRepository.create_invitation.call_args.kwargs[
            "token_hash"
        ]
        assert stored_hash == hash_token(result.token)
        assert result.token not in stored_hash

    @pytest.mark.asyncio
    async def test_non_owner_cannot_create_invitation(self):
        service = build_service()
        service.AuthorizationService.require_capability = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.create_invitation(
            WORKSPACE_ID, OTHER_USER := 2, _utcnow() + timedelta(hours=1), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)

    @pytest.mark.asyncio
    async def test_expired_deadline_is_rejected(self):
        service = build_service()

        result, error = await service.create_invitation(
            WORKSPACE_ID, OWNER_USER, _utcnow() - timedelta(hours=1), db=AsyncMock()
        )

        assert result is None
        assert error is not None


class TestRedeemInvitation:
    @pytest.mark.asyncio
    async def test_valid_token_creates_membership(self):
        service = build_service()
        service.InvitationRepository.get_invitation_by_hash = AsyncMock(
            return_value=invitation()
        )
        service.InvitationRepository.claim_invitation = AsyncMock(return_value=True)
        service.WorkspaceRepository.get_workspace = AsyncMock(return_value=workspace())
        service.MembershipRepository.create_membership = AsyncMock(
            return_value=MembershipRead(
                id=1,
                workspace_id=WORKSPACE_ID,
                user_id=REDEEMER_USER,
                capabilities=["read"],
                status="active",
            )
        )
        service.ActorRepository.upsert_actor_profile.return_value = object()
        db = AsyncMock()

        result, error = await service.redeem_invitation(
            "token-plano", REDEEMER_USER, actor_profile(), db=db
        )

        assert error is None
        assert result.user_id == REDEEMER_USER
        service.InvitationRepository.claim_invitation.assert_awaited_once()
        service.ActorRepository.upsert_actor_profile.assert_awaited_once()
        cast(Any, service.InvitationRepository).commit.assert_awaited_once_with(db)

    @pytest.mark.asyncio
    async def test_unknown_token_is_rejected_without_details(self):
        service = build_service()
        service.InvitationRepository.get_invitation_by_hash = AsyncMock(
            return_value=None
        )

        result, error = await service.redeem_invitation(
            "token-inexistente", REDEEMER_USER, actor_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, InvitationError)
        service.MembershipRepository.create_membership.assert_not_called()

    @pytest.mark.asyncio
    async def test_expired_token_is_rejected(self):
        service = build_service()
        service.InvitationRepository.get_invitation_by_hash = AsyncMock(
            return_value=invitation(expires_in_seconds=-10)
        )

        result, error = await service.redeem_invitation(
            "token-vencido", REDEEMER_USER, actor_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, InvitationExpiredError)
        service.MembershipRepository.create_membership.assert_not_called()

    @pytest.mark.asyncio
    async def test_revoked_token_is_rejected(self):
        service = build_service()
        service.InvitationRepository.get_invitation_by_hash = AsyncMock(
            return_value=invitation(revoked=True)
        )

        result, error = await service.redeem_invitation(
            "token-revocado", REDEEMER_USER, actor_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, InvitationRevokedError)
        service.MembershipRepository.create_membership.assert_not_called()

    @pytest.mark.asyncio
    async def test_redeemed_token_is_rejected(self):
        service = build_service()
        service.InvitationRepository.get_invitation_by_hash = AsyncMock(
            return_value=invitation(redeemed=True)
        )

        result, error = await service.redeem_invitation(
            "token-usado", REDEEMER_USER, actor_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, InvitationAlreadyRedeemedError)
        service.MembershipRepository.create_membership.assert_not_called()

    @pytest.mark.asyncio
    async def test_losing_the_race_does_not_create_membership(self):
        """Dos canjes simultáneos: solo uno reclama la invitación."""
        service = build_service()
        service.InvitationRepository.get_invitation_by_hash = AsyncMock(
            return_value=invitation()
        )
        service.InvitationRepository.claim_invitation = AsyncMock(return_value=False)
        service.WorkspaceRepository.get_workspace = AsyncMock(return_value=workspace())

        result, error = await service.redeem_invitation(
            "token-plano", REDEEMER_USER, actor_profile(), db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, InvitationAlreadyRedeemedError)
        service.MembershipRepository.create_membership.assert_not_called()

    @pytest.mark.asyncio
    async def test_actor_failure_rolls_back_claim_and_membership(self):
        service = build_service()
        service.InvitationRepository.get_invitation_by_hash.return_value = invitation()
        service.InvitationRepository.claim_invitation.return_value = True
        service.WorkspaceRepository.get_workspace.return_value = workspace()
        service.MembershipRepository.create_membership.return_value = MembershipRead(
            id=1,
            workspace_id=WORKSPACE_ID,
            user_id=REDEEMER_USER,
            capabilities=["read"],
            status="active",
        )
        service.ActorRepository.upsert_actor_profile.side_effect = RuntimeError("db failure")
        db = AsyncMock()

        result, error = await service.redeem_invitation(
            "token-plano", REDEEMER_USER, actor_profile(), db=db
        )

        assert result is None
        assert error is not None
        invitation_repository = cast(Any, service.InvitationRepository)
        invitation_repository.rollback.assert_awaited_once_with(db)
        invitation_repository.commit.assert_not_awaited()


class TestRevokeInvitation:
    @pytest.mark.asyncio
    async def test_owner_revokes_invitation(self):
        service = build_service()
        service.InvitationRepository.revoke_invitation = AsyncMock(
            return_value=invitation(revoked=True)
        )

        result, error = await service.revoke_invitation(
            WORKSPACE_ID, OWNER_USER, 42, db=AsyncMock()
        )

        assert error is None
        assert result.revoked_at is not None

    @pytest.mark.asyncio
    async def test_non_owner_cannot_revoke(self):
        service = build_service()
        service.AuthorizationService.require_capability = AsyncMock(
            return_value=(None, CapabilityDeniedError())
        )

        result, error = await service.revoke_invitation(
            WORKSPACE_ID, 3, 42, db=AsyncMock()
        )

        assert result is None
        assert isinstance(error, CapabilityDeniedError)
        service.InvitationRepository.revoke_invitation.assert_not_called()
