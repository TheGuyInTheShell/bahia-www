"""Publishing of executions after the commit, with durable recovery.

The service only persists; it knows nothing about the queue. The controller
publishes once the transaction is confirmed. If that publish fails, the row
stays `queued` and `recover_queued()` reclaims it, so a lost publish delays the
run instead of losing it.

`InMemoryExecutionQueue` is process-local: it covers tests and an explicitly
single-process deployment. With several workers each process has its own queue,
which is why the `claim` on the database row is the guarantee, not the transport.
See `execution-worker.md`.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from src.addons.automations.runtime.queue import InMemoryExecutionQueue

# ponytail: attempt ceiling, backoff and backpressure are worker policy, not
# domain rules. Constants here: changing them is changing the policy, and a knob
# for every hypothetical case is a knob nobody turns.
MAX_ATTEMPTS = 5
BASE_BACKOFF_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 30.0
MAX_QUEUE_DEPTH = 1000
LEASE_SECONDS = 300

# FR-031 retention: traces and finished runs are soft-deleted after this long, so
# the log stays queryable without growing forever. Ponytail: a retention sweep is
# a scheduled delete, not a new subsystem; wire it to cron when cron exists.
RETENTION_DAYS = 30


class PoisonMessageError(RuntimeError):
    """The job can neither run nor be retried; it goes to dead-letter."""


class QueueFullError(RuntimeError):
    """Backpressure: the queue is at capacity, so the job was not accepted."""


@dataclass(frozen=True)
class PublishOutcome:
    published: bool
    reason: str = ""


@dataclass
class DispatcherMetrics:
    published: int = 0
    publish_failures: int = 0
    recovered: int = 0
    dead_letter: int = 0
    dropped_over_capacity: int = 0
    oldest_queued_age: float = 0.0
    enqueued_at: dict[UUID, float] = field(default_factory=dict)


class ExecutionPublisher(Protocol):
    """Publish transport. Injectable: tests and production use a different one."""

    def publish(self, execution_id: UUID) -> None: ...

    def depth(self) -> int: ...


def backoff_delay(attempt: int, *, jitter: bool = True) -> float:
    """Bounded exponential backoff with jitter.

    The jitter is not decorative: without it, N retries of the same failure leave
    at the same millisecond and reproduce the outage that caused them.
    """
    raw = min(BASE_BACKOFF_SECONDS * (2 ** max(attempt - 1, 0)), MAX_BACKOFF_SECONDS)
    return random.uniform(0, raw) if jitter else raw


class InMemoryPublisher:
    """Publishes into the process-local in-memory queue."""

    def __init__(self, queue: InMemoryExecutionQueue) -> None:
        self.queue = queue

    def publish(self, execution_id: UUID) -> None:
        if self.queue.size >= MAX_QUEUE_DEPTH:
            raise QueueFullError(
                f"execution queue at capacity ({MAX_QUEUE_DEPTH}), backpressure"
            )
        self.queue.put(execution_id)

    def depth(self) -> int:
        return self.queue.size


class ExecutionDispatcher:
    """Publishes executions and tracks retries and dead-letter entries.

    `publish` is deliberately synchronous: the row is already committed, so there
    is nothing to transact. The worker does the real work.
    """

    def __init__(self, publisher: ExecutionPublisher) -> None:
        self.publisher = publisher
        self.metrics = DispatcherMetrics()
        self.attempts: dict[UUID, int] = {}
        self.dead_letter: dict[UUID, str] = {}

    # -- publishing ------------------------------------------------------

    def publish(self, execution_id: UUID) -> PublishOutcome:
        """Enqueues a committed job. Never propagates a transport failure."""
        self.attempts.setdefault(execution_id, 0)
        self.metrics.enqueued_at[execution_id] = _monotonic()
        try:
            self.publisher.publish(execution_id)
        except QueueFullError:
            self.metrics.dropped_over_capacity += 1
            return PublishOutcome(False, "queue_full")
        except Exception as exc:  # noqa: BLE001 - transport, not domain
            # Counted here, not in the worker: a publish that never lands is
            # exactly what the recovery loop has to give up on eventually.
            self.attempts[execution_id] = self.attempts.get(execution_id, 0) + 1
            self.metrics.publish_failures += 1
            return PublishOutcome(False, type(exc).__name__)
        self.metrics.published += 1
        return PublishOutcome(True)

    def recover_queued(self, execution_ids: list[UUID]) -> list[UUID]:
        """Reclaims `queued` rows whose original publish was lost."""
        recovered: list[UUID] = []
        for execution_id in execution_ids:
            attempt = self.attempts.get(execution_id, 0)
            if attempt >= MAX_ATTEMPTS:
                self.metrics.dead_letter += 1
                self.dead_letter[execution_id] = "max_attempts_exceeded"
                continue
            if self.publish(execution_id).published:
                recovered.append(execution_id)
        self.metrics.recovered += len(recovered)
        return recovered

    # -- retries ---------------------------------------------------------

    def register_failure(self, execution_id: UUID, error: BaseException) -> bool:
        """Records a failure. `True` if the job should be retried."""
        if isinstance(error, PoisonMessageError):
            self.dead_letter[execution_id] = str(error)
            self.metrics.dead_letter += 1
            return False
        self.attempts[execution_id] = self.attempts.get(execution_id, 0) + 1
        return self.attempts[execution_id] < MAX_ATTEMPTS

    def next_delay(self, execution_id: UUID) -> float:
        return backoff_delay(self.attempts.get(execution_id, 1))

    def forget(self, execution_id: UUID) -> None:
        self.attempts.pop(execution_id, None)
        self.metrics.enqueued_at.pop(execution_id, None)

    def observe_queue_age(self) -> float:
        """Oldest queue age in seconds. Feeds the status bar."""
        if not self.metrics.enqueued_at:
            self.metrics.oldest_queued_age = 0.0
            return 0.0
        now = _monotonic()
        self.metrics.oldest_queued_age = max(
            now - stamp for stamp in self.metrics.enqueued_at.values()
        )
        return self.metrics.oldest_queued_age


def _monotonic() -> float:
    return time.monotonic()


_DISPATCHER: ExecutionDispatcher | None = None


def get_dispatcher() -> ExecutionDispatcher:
    """Process dispatcher. Installed by the addon in `register()`."""
    global _DISPATCHER
    if _DISPATCHER is None:
        _DISPATCHER = ExecutionDispatcher(InMemoryPublisher(InMemoryExecutionQueue()))
    return _DISPATCHER


def set_dispatcher(dispatcher: ExecutionDispatcher | None) -> None:
    global _DISPATCHER
    _DISPATCHER = dispatcher


__all__ = [
    "BASE_BACKOFF_SECONDS",
    "DispatcherMetrics",
    "ExecutionDispatcher",
    "ExecutionPublisher",
    "InMemoryPublisher",
    "LEASE_SECONDS",
    "MAX_ATTEMPTS",
    "MAX_BACKOFF_SECONDS",
    "MAX_QUEUE_DEPTH",
    "PoisonMessageError",
    "PublishOutcome",
    "QueueFullError",
    "backoff_delay",
    "get_dispatcher",
    "set_dispatcher",
]
