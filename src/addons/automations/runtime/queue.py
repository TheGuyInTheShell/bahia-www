"""In-memory execution queue for tests and a single process."""

from __future__ import annotations

import asyncio
from uuid import UUID


class QueueClosedError(RuntimeError):
    """The queue no longer accepts jobs."""


class InMemoryExecutionQueue:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[UUID | None] = asyncio.Queue()
        self._inflight: set[UUID] = set()
        self._timers: set[asyncio.TimerHandle] = set()
        self._closed = False

    @property
    def size(self) -> int:
        return self._queue.qsize() + len(self._inflight)

    @property
    def inflight(self) -> int:
        return len(self._inflight)

    async def enqueue(self, execution_id: UUID) -> None:
        if self._closed:
            raise QueueClosedError("execution queue is closed")
        self._queue.put_nowait(execution_id)

    def put(self, execution_id: UUID) -> None:
        """Enqueues without `await`, for the post-commit dispatcher.

        The publisher already runs outside the commit, so it has no reason to
        yield: `put_nowait` with the same closed check as `enqueue`.
        """
        if self._closed:
            raise QueueClosedError("execution queue is closed")
        self._queue.put_nowait(execution_id)

    async def receive(self) -> UUID:
        # Check before awaiting, not after: a closed queue is empty, so `get()`
        # would block forever and the worker would hang instead of stopping.
        if self._closed:
            raise QueueClosedError("execution queue is closed")
        item = await self._queue.get()
        if item is None:
            raise QueueClosedError("execution queue is closed")
        self._inflight.add(item)
        return item

    async def acknowledge(self, execution_id: UUID) -> None:
        self._inflight.discard(execution_id)

    async def requeue(self, execution_id: UUID, delay: float) -> None:
        if self._closed:
            raise QueueClosedError("execution queue is closed")
        self._inflight.discard(execution_id)
        if delay <= 0:
            self._queue.put_nowait(execution_id)
            return
        timer = asyncio.get_running_loop().call_later(
            delay, self._put_delayed, execution_id
        )
        self._timers.add(timer)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for timer in tuple(self._timers):
            timer.cancel()
        self._timers.clear()
        self._queue.put_nowait(None)

    def _put_delayed(self, execution_id: UUID) -> None:
        if not self._closed:
            self._queue.put_nowait(execution_id)


__all__ = ["InMemoryExecutionQueue", "QueueClosedError"]
