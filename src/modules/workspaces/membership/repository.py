"""Repositorio del módulo de Membership.

Única capa que toca la base de Workspaces para el concepto Membership.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .constants import MEMBERSHIP_ACTIVE
from .models import WorkspaceMembership
from .schemas import MembershipRead


class MembershipRepository(Repository):
    async def commit(self, db: AsyncSession) -> None:
        """Confirma la transacción coordinada de onboarding."""
        await db.commit()

    async def rollback(self, db: AsyncSession) -> None:
        """Revierte la transacción coordinada de onboarding."""
        await db.rollback()

    @injectable
    async def get_membership(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[MembershipRead]:
        stmt = select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def create_membership(
        self,
        workspace_id: int,
        user_id: int,
        capabilities: list[str],
        auto_commit: bool = True,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[MembershipRead]:
        existing = await self.get_membership(workspace_id, user_id, db=db)
        if existing is not None:
            return existing
        row = WorkspaceMembership(
            workspace_id=workspace_id,
            user_id=user_id,
            capabilities=list(capabilities),
            status=MEMBERSHIP_ACTIVE,
        )
        await row.save(db, auto_commit=auto_commit)
        return self._to_schema(row)

    @injectable
    async def list_memberships(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[MembershipRead]:
        stmt = select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.is_deleted.is_(False),
        )
        rows = (
            (await db.execute(stmt.order_by(WorkspaceMembership.id))).scalars().all()
        )
        return [self._to_schema(row) for row in rows]

    @injectable
    async def list_workspace_ids_for_user(
        self,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[int]:
        """Workspaces en los que el User tiene una membresía activa."""
        stmt = select(WorkspaceMembership.workspace_id).where(
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.status == MEMBERSHIP_ACTIVE,
            WorkspaceMembership.is_deleted.is_(False),
        )
        return list((await db.execute(stmt)).scalars().all())

    @injectable
    async def update_membership_capabilities(
        self,
        membership_id: int,
        capabilities: list[str],
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[MembershipRead]:
        row = await WorkspaceMembership.find_one(db, membership_id)
        if row is None:
            return None
        row.capabilities = list(capabilities)
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row) -> MembershipRead:
        return MembershipRead(
            id=row.id,
            workspace_id=row.workspace_id,
            user_id=row.user_id,
            capabilities=list(row.capabilities or []),
            status=row.status,
            joined_at=row.joined_at,
        )
