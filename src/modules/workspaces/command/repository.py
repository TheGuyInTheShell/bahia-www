"""Repositorio del concepto CommandLog.

Única capa que toca la base de Workspaces para el concepto CommandLog.
"""

from datetime import datetime
from typing import Optional

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import CommandLog
from .schemas import CommandLogRead


class CommandLogRepository(Repository):
    @injectable
    async def append(
        self,
        user_id: int,
        command: str | None = None,
        argument: str | None = None,
        source: str = "pending_classification",
        status: str = "pending_classification",
        confidence: float | None = None,
        reason_codes: list[str] | None = None,
        language: str | None = None,
        workspace_id: int | None = None,
        session_id: int | None = None,
        actor_profile_id: int | None = None,
        operation_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> CommandLogRead:
        row = CommandLog(
            workspace_id=workspace_id,
            user_id=user_id,
            session_id=session_id,
            actor_profile_id=actor_profile_id,
            operation_id=operation_id,
            command=command,
            argument=argument,
            source=source,
            status=status,
            confidence=confidence,
            reason_codes=list(reason_codes or []),
            language=language,
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def update_entry(
        self,
        entry_id: int,
        data: dict,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> Optional[CommandLogRead]:
        row = await CommandLog.find_one(db, entry_id)
        if row is None:
            return None
        for field, value in data.items():
            setattr(row, field, value)
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def list_entries(
        self,
        workspace_id: int | None = None,
        user_id: int | None = None,
        command: str | None = None,
        status: str | None = None,
        source: str | None = None,
        since: datetime | None = None,
        limit: int = 25,
        offset: int = 0,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[CommandLogRead]:
        stmt = select(CommandLog).where(CommandLog.is_deleted.is_(False))
        stmt = self._apply_filters(
            stmt,
            workspace_id=workspace_id,
            user_id=user_id,
            command=command,
            status=status,
            source=source,
            since=since,
        )
        stmt = stmt.order_by(CommandLog.id.desc()).limit(limit).offset(offset)
        rows = (await db.execute(stmt)).scalars().all()
        return [self._to_schema(row) for row in rows]

    @injectable
    async def count_entries(
        self,
        workspace_id: int | None = None,
        user_id: int | None = None,
        command: str | None = None,
        status: str | None = None,
        source: str | None = None,
        since: datetime | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> int:
        stmt = select(func.count(CommandLog.id)).where(
            CommandLog.is_deleted.is_(False)
        )
        stmt = self._apply_filters(
            stmt,
            workspace_id=workspace_id,
            user_id=user_id,
            command=command,
            status=status,
            source=source,
            since=since,
        )
        return int((await db.execute(stmt)).scalar() or 0)

    def _apply_filters(self, stmt, **filters):
        if filters.get("workspace_id") is not None:
            stmt = stmt.where(CommandLog.workspace_id == filters["workspace_id"])
        if filters.get("user_id") is not None:
            stmt = stmt.where(CommandLog.user_id == filters["user_id"])
        if filters.get("command"):
            stmt = stmt.where(CommandLog.command == filters["command"])
        if filters.get("status"):
            stmt = stmt.where(CommandLog.status == filters["status"])
        if filters.get("source"):
            stmt = stmt.where(CommandLog.source == filters["source"])
        if filters.get("since") is not None:
            stmt = stmt.where(CommandLog.created_at >= filters["since"])
        return stmt

    def _to_schema(self, row) -> CommandLogRead:
        return CommandLogRead(
            id=row.id,
            workspace_id=row.workspace_id,
            user_id=row.user_id,
            session_id=row.session_id,
            actor_profile_id=row.actor_profile_id,
            operation_id=row.operation_id,
            command=row.command,
            argument=row.argument,
            source=row.source,
            status=row.status,
            confidence=row.confidence,
            reason_codes=list(row.reason_codes or []),
            language=row.language,
            created_at=row.created_at,
        )
