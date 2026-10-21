"""Repositorio del módulo de Audit.

Única capa que toca la base de Workspaces para el concepto AuditEvent. El
registro es append-only: no hay rutas de actualización ni de borrado.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_workspaces_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .models import AuditEvent
from .schemas import AuditEventRead


class AuditRepository(Repository):
    @injectable
    async def append(
        self,
        user_id: int,
        event_type: str,
        resource_ref: str = "",
        decision: str = "",
        reason_codes: list[str] | None = None,
        metadata: dict | None = None,
        operation_id: int | None = None,
        workspace_id: int | None = None,
        session_id: int | None = None,
        actor_profile_id: int | None = None,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> AuditEventRead:
        row = AuditEvent(
            operation_id=operation_id,
            workspace_id=workspace_id,
            session_id=session_id,
            user_id=user_id,
            actor_profile_id=actor_profile_id,
            event_type=event_type,
            resource_ref=resource_ref,
            decision=decision,
            reason_codes=list(reason_codes or []),
            metadata_redacted=dict(metadata or {}),
        )
        await row.save(db)
        return self._to_schema(row)

    @injectable
    async def list_events(
        self,
        workspace_id: int,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_workspaces_db),
    ) -> list[AuditEventRead]:
        stmt = (
            select(AuditEvent)
            .where(
                AuditEvent.workspace_id == workspace_id,
                AuditEvent.is_deleted.is_(False),
            )
            .order_by(AuditEvent.id)
            .limit(limit)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [self._to_schema(row) for row in rows]

    def _to_schema(self, row) -> AuditEventRead:
        return AuditEventRead(
            id=row.id,
            operation_id=row.operation_id,
            workspace_id=row.workspace_id,
            session_id=row.session_id,
            user_id=row.user_id,
            actor_profile_id=row.actor_profile_id,
            event_type=row.event_type,
            resource_ref=row.resource_ref,
            decision=row.decision,
            reason_codes=list(row.reason_codes or []),
            metadata_redacted=dict(row.metadata_redacted or {}),
            created_at=row.created_at,
        )
