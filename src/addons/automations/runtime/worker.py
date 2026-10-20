"""Worker lifecycle over an execution queue."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from uuid import UUID

from src.addons.automations.runtime.contracts import ExecutionQueue
from src.addons.automations.runtime.dispatcher import ExecutionDispatcher
from src.addons.automations.runtime.queue import QueueClosedError

ExecutionHandler = Callable[[UUID], Awaitable[None]]


class ExecutionWorker:
    """Consumes queued executions with bounded concurrency and bounded retries.

    Concurrency is a semaphore rather than a task per message: an unbounded fan
    out is how a worker turns a traffic spike into a database outage. A failure
    requeues with the dispatcher's backoff, and a poison message lands in its
    dead-letter instead of being retried forever.
    """

    def __init__(
        self,
        queue: ExecutionQueue,
        handler: ExecutionHandler,
        retry_delay: float = 0.0,
        *,
        dispatcher: ExecutionDispatcher | None = None,
        concurrency: int = 4,
    ) -> None:
        self.queue = queue
        self.handler = handler
        self.retry_delay = retry_delay
        self.dispatcher = dispatcher
        self.concurrency = max(1, concurrency)
        self._task: asyncio.Task[None] | None = None
        self._semaphore: asyncio.Semaphore | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self.running:
            return
        self._semaphore = asyncio.Semaphore(self.concurrency)
        self._task = asyncio.create_task(self._consume())

    async def stop(self) -> None:
        if self._task is None:
            await self.queue.close()
            return
        await self.queue.close()
        await self._task
        self._task = None

    async def run_once(self) -> UUID | None:
        try:
            execution_id = await self.queue.receive()
        except QueueClosedError:
            return None
        await self._process(execution_id)
        return execution_id

    async def _consume(self) -> None:
        inflight: set[asyncio.Task[None]] = set()
        while True:
            try:
                execution_id = await self.queue.receive()
            except QueueClosedError:
                # Let in-flight work finish so a shutdown does not orphan a
                # half-written execution; the recovery pass picks it up.
                if inflight:
                    await asyncio.gather(*inflight, return_exceptions=True)
                return
            assert self._semaphore is not None
            await self._semaphore.acquire()
            task = asyncio.create_task(self._guarded(execution_id))
            inflight.add(task)
            task.add_done_callback(inflight.discard)

    async def _guarded(self, execution_id: UUID) -> None:
        try:
            await self._process(execution_id)
        finally:
            if self._semaphore is not None:
                self._semaphore.release()

    async def _process(self, execution_id: UUID) -> None:
        try:
            await self.handler(execution_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            retry = True
            delay = self.retry_delay
            if self.dispatcher is not None:
                retry = self.dispatcher.register_failure(execution_id, exc)
                delay = self.dispatcher.next_delay(execution_id)
            if retry:
                await self.queue.requeue(execution_id, delay)
            else:
                # Terminal: the row keeps its trace and the dead-letter entry
                # says why, instead of retrying a message that cannot succeed.
                await self.queue.acknowledge(execution_id)
        else:
            if self.dispatcher is not None:
                self.dispatcher.forget(execution_id)
            await self.queue.acknowledge(execution_id)


__all__ = ["ExecutionHandler", "ExecutionWorker"]
