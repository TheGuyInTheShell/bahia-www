"""Queue en memoria para workers y recovery."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from src.addons.automations.runtime.queue import InMemoryExecutionQueue, QueueClosedError


@pytest.mark.asyncio
async def test_queue_delivers_and_acknowledges_execution() -> None:
    queue = InMemoryExecutionQueue()
    execution_id = uuid4()

    await queue.enqueue(execution_id)
    assert queue.size == 1
    assert await queue.receive() == execution_id
    assert queue.inflight == 1

    await queue.acknowledge(execution_id)
    assert queue.inflight == 0
    assert queue.size == 0


@pytest.mark.asyncio
async def test_queue_requeues_after_delay() -> None:
    queue = InMemoryExecutionQueue()
    execution_id = uuid4()

    await queue.requeue(execution_id, delay=0.01)
    assert await asyncio.wait_for(queue.receive(), timeout=1) == execution_id


@pytest.mark.asyncio
async def test_queue_close_wakes_receive() -> None:
    queue = InMemoryExecutionQueue()
    task = asyncio.create_task(queue.receive())
    await asyncio.sleep(0)
    await queue.close()

    with pytest.raises(QueueClosedError):
        await task
