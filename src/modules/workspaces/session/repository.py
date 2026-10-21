"""Repositorio del módulo de ChatSession.

Única capa que toca la base de Workspaces para el concepto ChatSession.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import ChatSession
from .schemas import ChatSessionRead


class SessionRepository(Repository):
    @injectable
    async def create_session(
        self,
        workspace_id: int,
        owner_user_id: int,
        actor_profile_id: int | None,
        kind: str,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> ChatSessionRead:
        row = ChatSession(
            workspace_id=workspace_id,
            owner_user_id=owner_user_id,
            actor_profile_id=actor_profile_id,
            kind=kind,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def get_session(
        self,
        session_id: int,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[ChatSessionRead]:
        row = await ChatSession.find_one(db, session_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def list_sessions(
        self,
        workspace_id: int,
        user_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[ChatSessionRead]:
        stmt = select(ChatSession).where(
            ChatSession.workspace_id == workspace_id,
            ChatSession.is_deleted.is_(False),
        )
        if user_id is not None:
            stmt = stmt.where(ChatSession.owner_user_id == user_id)
        rows = (await db.execute(stmt.order_by(ChatSession.id))).scalars().all()
        return [self._to_schema(row) for row in rows]

    def _to_schema(self, row) -> ChatSessionRead:
        return ChatSessionRead(
            id=row.id,
            workspace_id=row.workspace_id,
            owner_user_id=row.owner_user_id,
            actor_profile_id=row.actor_profile_id,
            kind=row.kind,
            status=row.status,
            created_at=row.created_at,
        )
