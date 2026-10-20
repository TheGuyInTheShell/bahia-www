"""Persistence for the execution handler, and the worker's handler factory.

This is the seam between the runtime and the database. `runtime/handler.py` takes
an `ExecutionStore` protocol, so the walk stays testable with an in-memory store
and the ORM stays behind this module.

The repositories are resolved from the shared IoC container, never instantiated
by hand: the worker runs on the addon's lifecycle task, outside any request, so it
opens its own session per operation.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.database import SessionAsync
from core.lib.register.container import resolve

from src.addons.automations.domain.repository import (
    AutomationRepository,
    AutomationVersionRepository,
    ExecutionRepository,
    NodeExecutionRepository,
)
from src.addons.automations.domain.schemas import AutomationVersionRead, NodeExecutionCreate
from src.addons.automations.domain.types import NodeEnvelope
from src.addons.automations.runtime.handler import run_execution
from src.addons.automations.runtime import envelope_cache
from src.addons.automations.runtime.dispatcher import LEASE_SECONDS


@contextlib.asynccontextmanager
async def _session() -> AsyncIterator[AsyncSession]:
    """A session per operation: the worker runs outside any request."""
    session = SessionAsync()
    try:
        yield session
    finally:
        await session.rollback()
        await session.close()


class SqlExecutionStore:
    """`ExecutionStore` over the real repositories."""

    async def load_version(self, version_id: int) -> AutomationVersionRead | None:
        with contextlib.suppress(Exception):
            repository = resolve(AutomationVersionRepository)
            async with _session() as session:
                return await repository.get_by_id(version_id, db=session)
        return None

    async def load_envelope(self, event_key: str) -> NodeEnvelope:
        # The trigger payload is not persisted: a run's trace would store
        # exactly the unredacted upstream data the spec forbids. It travels in
        # memory instead, keyed by the execution's `event_id` — which is the
        # event key `claim_event` wrote — so two runs of the same trigger node
        # do not read each other's price. A miss (another process, or a TTL
        # expiry) degrades to the empty envelope this always returned.
        return envelope_cache.take(event_key)

    async def claim_execution(self, execution_uid: UUID) -> bool:
        repository = resolve(ExecutionRepository)
        async with _session() as session:
            execution = await repository.claim(
                execution_uid, lease_seconds=LEASE_SECONDS, db=session
            )
            return execution is not None

    async def load_owner_id(self, execution_id: int) -> int | None:
        with contextlib.suppress(Exception):
            executions = resolve(ExecutionRepository)
            automations = resolve(AutomationRepository)
            async with _session() as session:
                execution = await executions.get_by_id(execution_id, db=session)
                if execution is None:
                    return None
                automation = await automations.get_by_id(execution.automation_id, db=session)
                return automation.owner_id if automation is not None else None
        return None

    async def mark_running(self, execution_id: int) -> None:
        now = datetime.now(timezone.utc)
        await self._update(
            execution_id,
            {
                "status": "running",
                "started_at": now,
                "lock_expires_at": now + timedelta(seconds=LEASE_SECONDS),
            },
        )

    async def is_cancelled(self, execution_id: int) -> bool:
        with contextlib.suppress(Exception):
            repository = resolve(ExecutionRepository)
            async with _session() as session:
                execution = await repository.get_by_id(execution_id, db=session)
                if execution is not None:
                    return execution.status == "cancelled"
        return False

    async def save_trace(self, execution_id: int, payload: NodeExecutionCreate) -> None:
        with contextlib.suppress(Exception):
            repository = resolve(NodeExecutionRepository)
            async with _session() as session:
                await repository.create(payload, db=session)
                await session.commit()
        await self._update(
            execution_id,
            {
                "lock_expires_at": datetime.now(timezone.utc)
                + timedelta(seconds=LEASE_SECONDS)
            },
        )

    async def close(
        self,
        execution_id: int,
        status: str,
        error_type: str | None,
        error_message: str | None,
        started_at: datetime,
        finished_at: datetime,
    ) -> None:
        await self._update(
            execution_id,
            {
                "status": status,  # type: ignore[dict-item]
                "error_type": error_type,  # type: ignore[dict-item]
                "error_message": error_message,
                "started_at": started_at,
                "finished_at": finished_at,
                "lock_expires_at": None,
            },
        )

    async def _update(self, execution_id: int, changes: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            repository = resolve(ExecutionRepository)
            async with _session() as session:
                execution = await repository.get_by_id(execution_id, db=session)
                if execution is not None:
                    await repository.update(execution.uid, changes, db=session)
                    await session.commit()


def build_handler(store: Any) -> Any:
    """The closure the worker calls with the queued execution id."""

    async def handler(execution_uid: UUID) -> None:
        claim = getattr(store, "claim_execution", None)
        if claim is not None and not await claim(execution_uid):
            return
        execution_id: int | None = None
        mode = "test"
        version_id = 0
        event_key = ""
        async with _session() as session:
            repository = resolve(ExecutionRepository)
            execution = await repository.get_by_uid(execution_uid, db=session)
            if execution is None:
                return
            execution_id = execution.id
            mode = execution.mode
            version_id = execution.automation_version_id
            event_key = execution.event_id or ""
        if execution_id is None:
            return
        await run_execution(
            execution_uid, execution_id, version_id, event_key, mode, store
        )

    return handler


__all__ = ["SqlExecutionStore", "build_handler"]
