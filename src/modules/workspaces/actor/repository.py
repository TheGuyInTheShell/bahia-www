"""Repositorio del módulo de Actor.

Capa que toca la base de Workspaces para el concepto ActorProfile. Un User
puede tener varios Actors dentro de un Workspace, por lo que las consultas
por ``(workspace_id, user_id)`` pueden devolver más de un perfil.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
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
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[ActorProfileRead]:
        stmt = (
            select(ActorProfile)
            .where(
                ActorProfile.workspace_id == workspace_id,
                ActorProfile.user_id == user_id,
                ActorProfile.is_deleted.is_(False),
            )
            .order_by(ActorProfile.id)
            .limit(1)
        )
        row = (await db.execute(stmt)).scalars().first()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def get_actor_profile_by_id(
        self,
        actor_profile_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[ActorProfileRead]:
        row = await self._find_actor_profile(actor_profile_id, db)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def create_actor_profile(
        self,
        workspace_id: int,
        user_id: int,
        title: str,
        knowledge_description: str,
        auto_commit: bool = True,
        db: AsyncSession = Depends(get_async_db),
    ) -> ActorProfileRead:
        row = ActorProfile(
            workspace_id=workspace_id,
            user_id=user_id,
            title=title,
            knowledge_description=knowledge_description,
            entry_requirements="",
        )
        await row.save(db, auto_commit=auto_commit)
        return self._to_schema(row)

    @injectable
    async def get_actor_profile_title(
        self,
        actor_profile_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[str]:
        """Título histórico del Actor, incluso si ya fue borrado."""
        stmt = select(ActorProfile.title).where(ActorProfile.id == actor_profile_id)
        return (await db.execute(stmt)).scalar_one_or_none()

    @injectable
    async def delete_actor_profile(
        self,
        actor_profile_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[ActorProfileRead]:
        row = await self._find_actor_profile(actor_profile_id, db)
        if row is None:
            return None
        row.is_deleted = True
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def update_actor_profile(
        self,
        actor_profile_id: int,
        title: Optional[str] = None,
        knowledge_description: Optional[str] = None,
        auto_commit: bool = True,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[ActorProfileRead]:
        row = await self._find_actor_profile(actor_profile_id, db)
        if row is None:
            return None
        changed = False
        if title is not None:
            row.title = title
            changed = True
        if knowledge_description is not None:
            row.knowledge_description = knowledge_description
            changed = True
        if changed:
            await row.save(db, auto_commit=auto_commit)
        return self._to_schema(row)

    @injectable
    async def upsert_actor_profile(
        self,
        workspace_id: int,
        user_id: int,
        title: str,
        knowledge_description: str,
        auto_commit: bool = True,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[ActorProfileRead]:
        existing = await self.get_actor_profile(workspace_id, user_id, db=db)
        if existing is not None:
            row = await self._find_actor_profile(existing.id, db)
            if row is None:
                return None
            row.title = title
            row.knowledge_description = knowledge_description
            await row.save(db, auto_commit=auto_commit)
            return self._to_schema(row)

        row = ActorProfile(
            workspace_id=workspace_id,
            user_id=user_id,
            title=title,
            knowledge_description=knowledge_description,
            entry_requirements="",
        )
        await row.save(db, auto_commit=auto_commit)
        return self._to_schema(row)

    @injectable
    async def list_actors(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[ActorSummary]:
        stmt = (
            select(ActorProfile)
            .where(
                ActorProfile.workspace_id == workspace_id,
                ActorProfile.is_deleted.is_(False),
            )
            .order_by(ActorProfile.id)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [
            ActorSummary(
                id=row.id,
                workspace_id=row.workspace_id,
                user_id=row.user_id,
                title=row.title,
            )
            for row in rows
        ]

    @injectable
    async def list_actor_profiles_by_user(
        self,
        workspace_id: int,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[ActorProfileRead]:
        stmt = (
            select(ActorProfile)
            .where(
                ActorProfile.workspace_id == workspace_id,
                ActorProfile.user_id == user_id,
                ActorProfile.is_deleted.is_(False),
            )
            .order_by(ActorProfile.id)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [self._to_schema(row) for row in rows]

    async def _find_actor_profile(
        self, actor_profile_id: int, db: AsyncSession
    ) -> Optional[ActorProfile]:
        stmt = select(ActorProfile).where(
            ActorProfile.id == actor_profile_id,
            ActorProfile.is_deleted.is_(False),
        )
        return (await db.execute(stmt)).scalar_one_or_none()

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
