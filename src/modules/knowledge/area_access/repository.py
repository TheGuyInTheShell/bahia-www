from fastapi import Depends
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from ..area.models import KnowledgeArea
from ..area.schemas import KnowledgeAreaRead
from ...roles.models import Role
from .models import RoleKnowledgeArea


class RoleKnowledgeAreaRepository(Repository):
    @staticmethod
    def _to_schema(row: KnowledgeArea) -> KnowledgeAreaRead:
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

    @injectable
    async def list_areas(
        self, db: AsyncSession = Depends(get_async_db)
    ) -> list[KnowledgeAreaRead]:
        rows = await db.execute(
            select(KnowledgeArea)
            .where(KnowledgeArea.is_deleted.is_(False))
            .order_by(KnowledgeArea.category, KnowledgeArea.slug)
        )
        return [self._to_schema(row) for row in rows.scalars()]

    @injectable
    async def list_role_area_ids(
        self, role_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> list[int]:
        rows = await db.execute(
            select(RoleKnowledgeArea.area_id).where(
                RoleKnowledgeArea.role_id == role_id
            )
        )
        return sorted(rows.scalars().all())

    @injectable
    async def list_allowed_area_keys(
        self, role_id: int, db: AsyncSession = Depends(get_async_db)
    ) -> set[tuple[str, str]]:
        rows = await db.execute(
            select(KnowledgeArea.category, KnowledgeArea.slug)
            .join(RoleKnowledgeArea, RoleKnowledgeArea.area_id == KnowledgeArea.id)
            .join(Role, Role.id == RoleKnowledgeArea.role_id)
            .where(
                RoleKnowledgeArea.role_id == role_id,
                KnowledgeArea.is_deleted.is_(False),
                Role.disabled.is_(False),
                Role.is_deleted.is_(False),
            )
        )
        return {(category, slug) for category, slug in rows.all()}

    @injectable
    async def list_assignments(
        self, db: AsyncSession = Depends(get_async_db)
    ) -> list[tuple[int, int, bool, bool]]:
        rows = await db.execute(
            select(
                RoleKnowledgeArea.role_id,
                RoleKnowledgeArea.area_id,
                Role.disabled,
                Role.is_deleted,
            )
            .join(Role, Role.id == RoleKnowledgeArea.role_id)
            .order_by(
                RoleKnowledgeArea.role_id,
                RoleKnowledgeArea.area_id,
            )
        )
        return [
            (role_id, area_id, disabled, is_deleted)
            for role_id, area_id, disabled, is_deleted in rows.all()
        ]

    @injectable
    async def replace_role_areas(
        self,
        role_id: int,
        area_ids: list[int],
        db: AsyncSession = Depends(get_async_db),
    ) -> list[KnowledgeAreaRead] | None:
        unique_ids = set(area_ids)
        if unique_ids:
            rows = await db.execute(
                select(KnowledgeArea).where(
                    KnowledgeArea.id.in_(unique_ids),
                    KnowledgeArea.is_deleted.is_(False),
                )
            )
            areas = list(rows.scalars())
            if len(areas) != len(unique_ids):
                return None
        else:
            areas = []

        await db.execute(
            delete(RoleKnowledgeArea).where(RoleKnowledgeArea.role_id == role_id)
        )
        db.add_all(
            RoleKnowledgeArea(role_id=role_id, area_id=area.id) for area in areas
        )
        await db.commit()
        return [
            self._to_schema(area)
            for area in sorted(areas, key=lambda item: (item.category, item.slug))
        ]
