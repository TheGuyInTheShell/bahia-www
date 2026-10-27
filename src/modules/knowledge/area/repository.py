"""Repositorio del módulo de KnowledgeArea.

Única capa que toca la base de Knowledge para el concepto KnowledgeArea.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .constants import AREA_ACTIVE
from .models import KnowledgeArea
from .schemas import KnowledgeAreaRead


class KnowledgeAreaRepository(Repository):
    @injectable
    async def create_area(
        self,
        category: str,
        slug: str,
        title: str,
        description: str,
        index_path: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> KnowledgeAreaRead:
        row = KnowledgeArea(
            category=category,
            slug=slug,
            title=title,
            description=description,
            index_path=index_path,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_area(
        self,
        area_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[KnowledgeAreaRead]:
        row = await KnowledgeArea.find_one(db, area_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def get_area_by_slug(
        self,
        category: str,
        slug: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[KnowledgeAreaRead]:
        stmt = select(KnowledgeArea).where(
            KnowledgeArea.category == category,
            KnowledgeArea.slug == slug,
            KnowledgeArea.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_areas(
        self,
        category: str | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[KnowledgeAreaRead]:
        stmt = select(KnowledgeArea).where(KnowledgeArea.is_deleted.is_(False))
        if category:
            stmt = stmt.where(KnowledgeArea.category == category)
        rows = (
            await db.execute(
                stmt.order_by(KnowledgeArea.category, KnowledgeArea.slug)
            )
        ).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def update_area(
        self,
        area_id: int,
        data: dict,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[KnowledgeAreaRead]:
        row = await KnowledgeArea.find_one(db, area_id)
        if row is None:
            return None
        for field, value in data.items():
            setattr(row, field, value)
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row) -> KnowledgeAreaRead:
        return KnowledgeAreaRead(
            id=row.id,
            category=row.category,
            slug=row.slug,
            title=row.title,
            description=row.description,
            index_path=row.index_path,
            status=row.status,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
