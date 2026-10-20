"""Recovery scan: estados recuperables y hook genérico de startup."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI

from core.lib.register import addon_loader
from src.addons.automations.addon import AutomationsAddon
from src.addons.automations.domain.repository import ExecutionRepository
from src.addons.automations.domain.schemas import ExecutionRecoveryRead
from src.addons.automations.domain.types import ExecutionStatus
from src.addons.automations.runtime.queue import InMemoryExecutionQueue
from src.addons.automations.runtime.recovery import (
    ExecutionSnapshot,
    RepositoryRecoverySource,
    RecoveryQueue,
    apply_recovery_plan,
    scan_recoveries,
    scan_recovery_source,
)
from src.addons.automations.runtime.worker import ExecutionWorker


def test_scan_recoveries_separates_enqueue_retry_and_active_work() -> None:
    now = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)
    queued = ExecutionSnapshot(uuid4(), "queued", "test", now - timedelta(minutes=2))
    expired = ExecutionSnapshot(
        uuid4(), "running", "live", now - timedelta(minutes=10),
        lock_expires_at=now - timedelta(minutes=1),
    )
    active = ExecutionSnapshot(
        uuid4(), "waiting", "live", now - timedelta(minutes=1),
        lock_expires_at=now + timedelta(minutes=5),
    )
    stale = ExecutionSnapshot(uuid4(), "waiting", "test", now - timedelta(minutes=10))
    completed = ExecutionSnapshot(uuid4(), "completed", "test", now - timedelta(hours=1))

    plan = scan_recoveries(
        [queued, expired, active, stale, completed],
        now=now,
        stale_after=timedelta(minutes=5),
    )

    assert plan.enqueue == (queued.execution_id,)
    assert plan.retry == (expired.execution_id,)
    assert plan.review == (stale.execution_id,)


@pytest.mark.asyncio
async def test_addon_recovery_hook_uses_registered_source() -> None:
    now = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)
    queued = ExecutionSnapshot(uuid4(), "queued", "test", now)

    class Source:
        async def pending(self) -> tuple[ExecutionSnapshot, ...]:
            return (queued,)

    addon = AutomationsAddon()
    addon.recovery_source = Source()
    await addon.recover()

    assert addon.recovery_plan is not None
    assert addon.recovery_plan.enqueue == (queued.execution_id,)


@pytest.mark.asyncio
async def test_addon_stays_ready_when_recovery_fails() -> None:
    """Sin esquema (migraciones sin aplicar) el addon opera, solo sin recovery."""
    from core.lib.register.addon_loader import ready_addons

    class BrokenSource:
        async def pending(self) -> tuple[ExecutionSnapshot, ...]:
            raise RuntimeError('relation "automation_executions" does not exist')

    addon = AutomationsAddon()
    addon.recovery_source = BrokenSource()
    app = FastAPI()
    app.state.addons = [addon]
    app.state.database_available = True

    await ready_addons(app)

    assert addon.ready_called is True
    assert "automations" in app.state.addons_ready


@pytest.mark.asyncio
async def test_addon_skips_recovery_when_database_is_unavailable() -> None:
    app = FastAPI()
    app.state.database_available = False

    class Source:
        async def pending(self) -> tuple[ExecutionSnapshot, ...]:
            raise AssertionError("recovery must not query an unavailable database")

    addon = AutomationsAddon()
    addon.recovery_source = Source()
    await addon.recover(app)

    assert addon.recovery_plan is None
    assert addon.recovery_result is None


@pytest.mark.asyncio
async def test_loader_runs_recovery_before_ready() -> None:
    now = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)
    queued = ExecutionSnapshot(uuid4(), "queued", "test", now)

    class Source:
        async def pending(self) -> tuple[ExecutionSnapshot, ...]:
            return (queued,)

    addon = AutomationsAddon()
    addon.recovery_source = Source()
    app = FastAPI()
    app.state.addons = [addon]

    await addon_loader.ready_addons(app)

    assert addon.recovery_plan is not None
    assert addon.recovery_plan.enqueue == (queued.execution_id,)
    assert addon.ready_called is True


@pytest.mark.asyncio
async def test_addon_recovery_applies_queue_actions() -> None:
    execution_id = uuid4()
    queued: list[UUID] = []

    class Source:
        async def pending(self) -> tuple[ExecutionSnapshot, ...]:
            return (ExecutionSnapshot(execution_id, "queued", "test", datetime.now().astimezone()),)

    class Queue:
        async def enqueue(self, value: UUID) -> None:
            queued.append(value)

        async def requeue(self, value: UUID, delay: float) -> None:
            return None

    addon = AutomationsAddon()
    addon.recovery_source = Source()
    addon.recovery_queue = cast(RecoveryQueue, Queue())
    await addon.recover()

    assert queued == [execution_id]
    assert addon.recovery_result is not None
    assert addon.recovery_result.enqueued == (execution_id,)


@pytest.mark.asyncio
async def test_repository_recovery_source_maps_schemas_without_orm() -> None:
    execution_id = uuid4()
    now = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)

    class Reader:
        async def list_recoverable(self) -> list[ExecutionRecoveryRead]:
            return [
                ExecutionRecoveryRead(
                    execution_id=execution_id,
                    status="queued",
                    mode="test",
                    updated_at=now,
                )
            ]

    snapshots = await RepositoryRecoverySource(Reader()).pending()
    assert snapshots == (
        ExecutionSnapshot(execution_id, "queued", "test", now),
    )


@pytest.mark.asyncio
async def test_apply_recovery_plan_queues_only_recoverable_actions() -> None:
    enqueue_id = uuid4()
    retry_id = uuid4()
    review_id = uuid4()
    queued: list[object] = []
    requeued: list[tuple[object, float]] = []

    class Queue:
        async def enqueue(self, execution_id: object) -> None:
            queued.append(execution_id)

        async def requeue(self, execution_id: object, delay: float) -> None:
            requeued.append((execution_id, delay))

    plan_result = await apply_recovery_plan(
        plan=scan_recoveries(
            [
                ExecutionSnapshot(enqueue_id, "queued", "test", now := datetime.now().astimezone()),
                ExecutionSnapshot(
                    retry_id, "running", "live", now,
                    lock_expires_at=now - timedelta(seconds=1),
                ),
                ExecutionSnapshot(review_id, "waiting", "test", now - timedelta(hours=1)),
            ],
            now=now,
        ),
        queue=Queue(),
        retry_delay=2.5,
    )

    assert queued == [enqueue_id]
    assert requeued == [(retry_id, 2.5)]
    assert plan_result.review == (review_id,)


@pytest.mark.asyncio
async def test_execution_repository_returns_recovery_schema() -> None:
    execution_id = uuid4()
    now = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)
    row = SimpleNamespace(
        uid=str(execution_id),
        status="queued",
        mode="test",
        updated_at=now,
        lock_expires_at=None,
        deleted_at=None,
    )
    result = Mock()
    result.scalars.return_value.all.return_value = [row]
    db = AsyncMock()
    db.execute.return_value = result

    rows = await ExecutionRepository().list_recoverable(db=db)

    assert rows == [
        ExecutionRecoveryRead(
            execution_id=execution_id,
            status="queued",
            mode="test",
            updated_at=now,
        )
    ]


class _DurableExecutions:
    """Store mínimo que emula la fila durable de `automation_executions`."""

    def __init__(self, execution_id: UUID) -> None:
        self.execution_id = execution_id
        self.status = "queued"
        self.updated_at = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)
        self.lock_expires_at: datetime | None = None
        self.attempts = 0

    async def pending(self) -> tuple[ExecutionSnapshot, ...]:
        return (
            ExecutionSnapshot(
                execution_id=self.execution_id,
                status=cast(ExecutionStatus, self.status),
                mode="live",
                updated_at=self.updated_at,
                lock_expires_at=self.lock_expires_at,
            ),
        )


@pytest.mark.asyncio
async def test_worker_restart_recovers_locked_execution_and_finishes_it() -> None:
    """El worker muere con la ejecución bloqueada; recovery + worker nuevo la terminan."""
    execution_id = uuid4()
    store = _DurableExecutions(execution_id)
    handler_calls: list[UUID] = []

    async def crash_on_first_attempt(value: UUID) -> None:
        handler_calls.append(value)
        if len(handler_calls) == 1:
            store.status = "running"
            store.updated_at = datetime(2026, 9, 25, 12, 0, tzinfo=timezone.utc)
            store.lock_expires_at = datetime(2026, 9, 25, 12, 1, tzinfo=timezone.utc)
            raise RuntimeError("worker died mid-execution")

    first_queue = InMemoryExecutionQueue()
    first_worker = ExecutionWorker(first_queue, crash_on_first_attempt)
    await first_queue.enqueue(execution_id)
    assert await first_worker.run_once() == execution_id
    await first_queue.close()
    assert store.status == "running"

    # El lock expira durante el downtime: el scan lo manda a retry, no a review.
    now = datetime(2026, 9, 25, 12, 2, tzinfo=timezone.utc)
    plan = await scan_recovery_source(store, now=now)
    assert plan.retry == (execution_id,)
    assert plan.review == ()

    second_queue = InMemoryExecutionQueue()
    await apply_recovery_plan(plan, queue=second_queue, retry_delay=0.0)

    async def finish(value: UUID) -> None:
        handler_calls.append(value)
        store.status = "completed"
        store.lock_expires_at = None

    second_worker = ExecutionWorker(second_queue, finish)
    assert await second_worker.run_once() == execution_id
    await second_queue.close()

    assert handler_calls == [execution_id, execution_id]
    assert store.status == "completed"
