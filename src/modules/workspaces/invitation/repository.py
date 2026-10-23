"""Repositorio del módulo de Invitation.

Única capa que toca la base de Workspaces para el concepto Invitation. El
canje se resuelve con un ``UPDATE`` condicional: dos canjes simultáneos
ejecutan la misma sentencia y solo uno afecta a una fila.
"""

from datetime import datetime
from typing import Optional

from fastapi import Depends
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository
from core.utils.clock import utcnow

from .constants import (
    INVITATION_ACTIVE,
    INVITATION_EXPIRED,
    INVITATION_REDEEMED,
    INVITATION_REVOKED,
)
from .models import Invitation
from .schemas import InvitationRead


class InvitationRepository(Repository):
    async def commit(self, db: AsyncSession) -> None:
        """Confirma el canje, la membresía y el Actor en una transacción."""
        await db.commit()

    async def rollback(self, db: AsyncSession) -> None:
        """Revierte por completo un canje fallido."""
        await db.rollback()

    @injectable
    async def create_invitation(
        self,
        workspace_id: int,
        token_hash: str,
        expires_at: datetime,
        created_by_user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> InvitationRead:
        row = Invitation(
            workspace_id=workspace_id,
            token_hash=token_hash,
            expires_at=expires_at,
            created_by_user_id=created_by_user_id,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_invitation_by_hash(
        self,
        token_hash: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[InvitationRead]:
        stmt = select(Invitation).where(
            Invitation.token_hash == token_hash,
            Invitation.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def claim_invitation(
        self,
        invitation_id: int,
        redeemed_by_user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> bool:
        """Reclama la invitación de forma atómica.

        El ``UPDATE`` condicional es el punto de exclusión: solo una
        transacción puede marcar la invitación como consumida. La otra
        recibe ``False`` y no crea membresía.
        """
        stmt = (
            update(Invitation)
            .where(
                Invitation.id == invitation_id,
                Invitation.redeemed_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.is_deleted.is_(False),
            )
            .values(
                redeemed_at=utcnow(),
                redeemed_by_user_id=redeemed_by_user_id,
            )
        )
        result = await db.execute(stmt)
        return bool(result.rowcount)

    @injectable
    async def revoke_invitation(
        self,
        invitation_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[InvitationRead]:
        row = await Invitation.find_one(db, invitation_id)
        if row is None:
            return None
        row.revoked_at = utcnow()
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def list_invitations(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[InvitationRead]:
        stmt = select(Invitation).where(
            Invitation.workspace_id == workspace_id,
            Invitation.is_deleted.is_(False),
        )
        rows = (await db.execute(stmt.order_by(Invitation.id))).scalars().all()
        return [self._to_schema(row) for row in rows]

    def _to_schema(self, row) -> InvitationRead:
        if row.revoked_at is not None:
            status = INVITATION_REVOKED
        elif row.redeemed_at is not None:
            status = INVITATION_REDEEMED
        elif row.expires_at is not None and row.expires_at <= utcnow():
            status = INVITATION_EXPIRED
        else:
            status = INVITATION_ACTIVE
        return InvitationRead(
            id=row.id,
            workspace_id=row.workspace_id,
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
            redeemed_at=row.redeemed_at,
            created_by_user_id=row.created_by_user_id,
            status=status,
        )
