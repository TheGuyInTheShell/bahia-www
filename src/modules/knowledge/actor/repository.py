"""Persistencia del perfil global de Actor para Knowledge."""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import KnowledgeActorProfile
from .schemas import KnowledgeActorRead


class KnowledgeActorRepository(Repository):
    @injectable
    async def get_by_user_id(
        self,
        user_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[KnowledgeActorRead]:
        stmt = select(KnowledgeActorProfile).where(
            KnowledgeActorProfile.user_id == user_id,
            KnowledgeActorProfile.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        return self._to_schema(row) if row is not None else None

    @injectable
    async def upsert_actor_profile(
        self,
        user_id: int,
        title: str,
        knowledge_description: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> KnowledgeActorRead:
        existing = await self.get_by_user_id(user_id, db=db)
        if existing is not None:
            row = await KnowledgeActorProfile.find_one(db, existing.id)
            row.title = title
            row.knowledge_description = knowledge_description
        else:
            row = KnowledgeActorProfile(
                user_id=user_id,
                title=title,
                knowledge_description=knowledge_description,
            )
        await row.save(db)
        return self._to_schema(row)

    @staticmethod
    def _to_schema(row: KnowledgeActorProfile) -> KnowledgeActorRead:
        return KnowledgeActorRead(
            id=row.id,
            user_id=row.user_id,
            title=row.title,
            knowledge_description=row.knowledge_description,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
