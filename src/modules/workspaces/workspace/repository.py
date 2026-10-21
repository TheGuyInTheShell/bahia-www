"""Repositorio del módulo de Workspace.

Única capa que toca la base de Workspaces para el concepto Workspace.
Devuelve schemas Pydantic (o ``None``) y nunca lanza excepciones de
negocio: la decisión es del service.
"""

from datetime import datetime
from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository
from core.utils.clock import utcnow

from .constants import WORKSPACE_STATUS_ACTIVE
from .models import Workspace
from .schemas import WorkspaceListItem, WorkspaceRead


class WorkspaceRepository(Repository):
    @injectable
    async def create_workspace(
        self,
        slug: str,
        title: str,
        description: str,
        goals: str,
        visibility: str,
        access_mode: str,
        owner_user_id: int,
        repo_ref: str,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> WorkspaceRead:
        row = Workspace(
            slug=slug,
            title=title,
            description=description,
            goals=goals,
            visibility=visibility,
            access_mode=access_mode,
            owner_user_id=owner_user_id,
            repo_ref=repo_ref,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_workspace(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[WorkspaceRead]:
        row = await Workspace.find_one(db, workspace_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def get_workspace_by_slug(
        self,
        slug: str,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[WorkspaceRead]:
        stmt = select(Workspace).where(
            Workspace.slug == slug, Workspace.is_deleted.is_(False)
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_workspaces_for_user(
        self,
        member_workspace_ids: list[int],
        include_archived: bool = False,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[WorkspaceListItem]:
        """Workspaces públicos activos más los privados con membership."""
        stmt = select(Workspace).where(Workspace.is_deleted.is_(False))
        if not include_archived:
            stmt = stmt.where(Workspace.status == WORKSPACE_STATUS_ACTIVE)
        stmt = stmt.where(
            (Workspace.visibility == "public") | (Workspace.id.in_(member_workspace_ids))
        )
        rows = (await db.execute(stmt.order_by(Workspace.id))).scalars().all()
        return [self._to_list_item(row) for row in rows]

    @injectable
    async def update_workspace(
        self,
        workspace_id: int,
        data: dict,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[WorkspaceRead]:
        row = await Workspace.find_one(db, workspace_id)
        if row is None:
            return None
        for field, value in data.items():
            setattr(row, field, value)
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def archive_workspace(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[WorkspaceRead]:
        row = await Workspace.find_one(db, workspace_id)
        if row is None:
            return None
        row.access_mode_before_archive = row.access_mode
        row.access_mode = "read"
        row.status = "archived"
        row.archived_at = utcnow()
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def restore_workspace(
        self,
        workspace_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[WorkspaceRead]:
        row = await Workspace.find_one(db, workspace_id)
        if row is None:
            return None
        row.status = WORKSPACE_STATUS_ACTIVE
        row.access_mode = row.access_mode_before_archive or "read"
        row.access_mode_before_archive = None
        row.archived_at = None
        await row.save(db)
        return self._to_schema(row)

    def _to_schema(self, row) -> WorkspaceRead:
        return WorkspaceRead(
            id=row.id,
            uid=row.uid,
            slug=row.slug,
            title=row.title,
            description=row.description,
            goals=row.goals,
            visibility=row.visibility,
            access_mode=row.access_mode,
            owner_user_id=row.owner_user_id,
            status=row.status,
            repo_ref=row.repo_ref,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _to_list_item(self, row) -> WorkspaceListItem:
        return WorkspaceListItem(
            id=row.id,
            uid=row.uid,
            slug=row.slug,
            title=row.title,
            description=row.description,
            visibility=row.visibility,
            access_mode=row.access_mode,
            status=row.status,
            owner_user_id=row.owner_user_id,
        )
