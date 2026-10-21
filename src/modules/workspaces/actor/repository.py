"""Repositorio del módulo de Actor.

Única capa que toca la base de Workspaces para el concepto ActorProfile.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import ActorProfile
from .schemas import ActorProfileRead, ActorSummary


class ActorRepository(Repository):
    @injectable
    async def get_actor_profile(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[ActorProfileRead]:
        stmt = select(ActorProfile).where(
            ActorProfile.workspace_id == workspace_id,
            ActorProfile.user_id == user_id,
            ActorProfile.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def get_actor_profile_by_id(
        self,
        actor_profile_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[ActorProfileRead]:
        row = await ActorProfile.find_one(db, actor_profile_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def upsert_actor_profile(
        self,
        workspace_id: int,
        user_id: int,
        title: str,
        knowledge_description: str,
        entry_requirements: str,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ActorProfileRead:
        existing = await self.get_actor_profile(workspace_id, user_id, db=db)
        if existing is not None:
            row = await ActorProfile.find_one(db, existing.id)
            row.title = title
            row.knowledge_description = knowledge_description
            row.entry_requirements = entry_requirements
            await row.save(db)
            return self._to_schema(row)

        row = ActorProfile(
            workspace_id=workspace_id,
            user_id=user_id,
            title=title,
            knowledge_description=knowledge_description,
            entry_requirements=entry_requirements,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def list_actors(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[ActorSummary]:
        stmt = select(ActorProfile).where(
            ActorProfile.workspace_id == workspace_id,
            ActorProfile.is_deleted.is_(False),
        )
        rows = (await db.execute(stmt.order_by(ActorProfile.id))).scalars().all()
        return [
            ActorSummary(
                id=row.id,
                workspace_id=row.workspace_id,
                user_id=row.user_id,
                title=row.title,
            )
            for row in rows
        ]

    def _to_schema(self, row) -> ActorProfileRead:
        return ActorProfileRead(
            id=row.id,
            workspace_id=row.workspace_id,
            user_id=row.user_id,
            title=row.title,
            knowledge_description=row.knowledge_description,
            entry_requirements=row.entry_requirements,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
