"""Repositorio del módulo de Operation.

Única capa que toca la base de Workspaces para el concepto Operation.
"""

from typing import Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_async_db
from core.lib.decorators.injectable import injectable
from core.lib.register.repository import Repository

from .constants import OPERATION_ACCEPTED
from .models import Operation
from .schemas import OperationRead


class OperationRepository(Repository):
    @injectable
    async def get_operation_by_idempotency(
        self,
        actor_user_id: int,
        idempotency_key: str,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[OperationRead]:
        stmt = select(Operation).where(
            Operation.actor_user_id == actor_user_id,
            Operation.idempotency_key == idempotency_key,
            Operation.is_deleted.is_(False),
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def create_operation(
        self,
        actor_user_id: int,
        idempotency_key: str,
        kind: str,
        request_hash: str,
        workspace_id: int | None = None,
        actor_profile_id: int | None = None,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[OperationRead]:
        row = Operation(
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            actor_profile_id=actor_profile_id,
            kind=kind,
            status=OPERATION_ACCEPTED,
            request_hash=request_hash,
            idempotency_key=idempotency_key,
        )
        try:
            await row.save(db)
        except IntegrityError:
            await db.rollback()
            return None
        return self._to_schema(row)

    @injectable
    async def get_operation(
        self,
        operation_id: int,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[OperationRead]:
        row = await Operation.find_one(db, operation_id)
        if row is None:
            return None
        return self._to_schema(row)

    @injectable
    async def update_operation(
        self,
        operation_id: int,
        data: dict,
        db: AsyncSession = Depends(get_async_db),
    ) -> Optional[OperationRead]:
        row = await Operation.find_one(db, operation_id)
        if row is None:
            return None
        for field, value in data.items():
            setattr(row, field, value)
        try:
            await row.save(db)
        except IntegrityError:
            await db.rollback()
            return None
        return self._to_schema(row)

    @injectable
    async def list_operations(
        self,
        workspace_id: int,
        status: str | None = None,
        after_id: int | None = None,
        limit: int = 50,
        db: AsyncSession = Depends(get_async_db),
    ) -> list[OperationRead]:
        stmt = select(Operation).where(
            Operation.workspace_id == workspace_id,
            Operation.is_deleted.is_(False),
        )
        if status is not None:
            stmt = stmt.where(Operation.status == status)
        if after_id is not None:
            stmt = stmt.where(Operation.id > after_id)
        stmt = stmt.order_by(Operation.id).limit(limit)
        rows = (await db.execute(stmt)).scalars().all()
        return [self._to_schema(row) for row in rows]

    def _to_schema(self, row) -> OperationRead:
        return OperationRead(
            id=row.id,
            workspace_id=row.workspace_id,
            actor_user_id=row.actor_user_id,
            actor_profile_id=row.actor_profile_id,
            kind=row.kind,
            status=row.status,
            request_hash=row.request_hash,
            result_ref=row.result_ref,
            failure_code=row.failure_code,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
