"""Plan de recuperación de ejecuciones sin reejecutar trabajo a ciegas."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol, Sequence
from uuid import UUID

from src.addons.automations.domain.schemas import ExecutionRecoveryRead
from src.addons.automations.domain.types import ExecutionMode, ExecutionStatus


@dataclass(frozen=True)
class ExecutionSnapshot:
    execution_id: UUID
    status: ExecutionStatus
    mode: ExecutionMode
    updated_at: datetime
    lock_expires_at: datetime | None = None


@dataclass(frozen=True)
class RecoveryPlan:
    enqueue: tuple[UUID, ...] = ()
    retry: tuple[UUID, ...] = ()
    review: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class RecoveryResult:
    enqueued: tuple[UUID, ...] = ()
    requeued: tuple[UUID, ...] = ()
    review: tuple[UUID, ...] = ()


class RecoverySource(Protocol):
    async def pending(self) -> Sequence[ExecutionSnapshot]: ...


class RecoveryReader(Protocol):
    async def list_recoverable(self) -> Sequence[ExecutionRecoveryRead]: ...


class RecoveryQueue(Protocol):
    async def enqueue(self, execution_id: UUID) -> None: ...
    async def requeue(self, execution_id: UUID, delay: float) -> None: ...


class RepositoryRecoverySource:
    def __init__(self, reader: RecoveryReader) -> None:
        self.reader = reader

    async def pending(self) -> tuple[ExecutionSnapshot, ...]:
        rows = await self.reader.list_recoverable()
        return tuple(
            ExecutionSnapshot(
                execution_id=row.execution_id,
                status=row.status,
                mode=row.mode,
                updated_at=row.updated_at,
                lock_expires_at=row.lock_expires_at,
            )
            for row in rows
        )


def scan_recoveries(
    snapshots: Sequence[ExecutionSnapshot],
    now: datetime,
    stale_after: timedelta = timedelta(minutes=5),
) -> RecoveryPlan:
    """Clasifica queued, locks expirados y trabajo stale sin ejecutarlo."""
    enqueue: list[UUID] = []
    retry: list[UUID] = []
    review: list[UUID] = []
    stale_before = now - stale_after

    for snapshot in snapshots:
        if snapshot.status == "queued":
            enqueue.append(snapshot.execution_id)
        elif snapshot.status in ("running", "waiting"):
            if snapshot.lock_expires_at is not None and snapshot.lock_expires_at <= now:
                retry.append(snapshot.execution_id)
            elif snapshot.updated_at <= stale_before:
                review.append(snapshot.execution_id)

    return RecoveryPlan(tuple(enqueue), tuple(retry), tuple(review))


async def scan_recovery_source(
    source: RecoverySource,
    now: datetime | None = None,
    stale_after: timedelta = timedelta(minutes=5),
) -> RecoveryPlan:
    """Obtiene snapshots pendientes y devuelve el plan de recuperación."""
    snapshots = await source.pending()
    return scan_recoveries(snapshots, now or datetime.now(timezone.utc), stale_after)


async def apply_recovery_plan(
    plan: RecoveryPlan,
    queue: RecoveryQueue,
    retry_delay: float = 0.0,
) -> RecoveryResult:
    """Entrega solo enqueue/retry; review queda para inspección manual."""
    for execution_id in plan.enqueue:
        await queue.enqueue(execution_id)
    for execution_id in plan.retry:
        await queue.requeue(execution_id, retry_delay)
    return RecoveryResult(plan.enqueue, plan.retry, plan.review)


__all__ = [
    "ExecutionSnapshot",
    "RecoveryPlan",
    "RecoveryQueue",
    "RecoveryReader",
    "RecoveryResult",
    "RecoverySource",
    "RepositoryRecoverySource",
    "apply_recovery_plan",
    "scan_recoveries",
    "scan_recovery_source",
]
