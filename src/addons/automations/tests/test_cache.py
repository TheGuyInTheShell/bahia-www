"""Cache primitives y coordinator de automations (Phase 4)."""

from __future__ import annotations

import asyncio
import os
from typing import Any
from unittest.mock import AsyncMock

import pytest

from core.lib.base.cache_provider import CacheProvider
from plugins.redis.includes.provider import RedisProvider
from src.addons.automations.runtime.cache import AutomationCache


class MemoryCache(CacheProvider):
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.lock = asyncio.Lock()

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        async with self.lock:
            self.values[key] = value

    async def get(self, key: str) -> Any:
        async with self.lock:
            return self.values.get(key)

    async def delete(self, key: str) -> None:
        async with self.lock:
            self.values.pop(key, None)

    async def exists(self, key: str) -> bool:
        async with self.lock:
            return key in self.values

    async def clear(self) -> None:
        async with self.lock:
            self.values.clear()

    async def remember(self, key: str, ttl: int, callback):
        value = await self.get(key)
        if value is not None:
            return value
        value = callback()
        if asyncio.iscoroutine(value):
            value = await value
        await self.set(key, value, ttl)
        return value

    async def flush_pattern(self, pattern: str) -> int:
        return 0

    async def set_if_absent(self, key: str, value: Any, ttl: int | None = None) -> bool:
        async with self.lock:
            if key in self.values:
                return False
            self.values[key] = value
            return True

    async def delete_if_value(self, key: str, value: Any) -> bool:
        async with self.lock:
            if self.values.get(key) != value:
                return False
            del self.values[key]
            return True


@pytest.mark.asyncio
async def test_automation_cache_dedupe_and_owner_lock() -> None:
    cache = AutomationCache(MemoryCache())

    assert await cache.claim_event("live", 1, 2, "webhook", "evt-1", ttl=60) is True
    assert await cache.claim_event("live", 1, 2, "webhook", "evt-1", ttl=60) is False
    assert await cache.acquire_lock("exec-1", "worker-a", ttl=30) is True
    assert await cache.acquire_lock("exec-1", "worker-b", ttl=30) is False
    assert await cache.release_lock("exec-1", "worker-b") is False
    assert await cache.release_lock("exec-1", "worker-a") is True


@pytest.mark.asyncio
async def test_automation_cache_namespaces_test_and_live() -> None:
    provider = MemoryCache()
    cache = AutomationCache(provider)

    assert await cache.claim_event("test", 1, 2, "manual", "evt-1", ttl=60) is True
    assert await cache.claim_event("live", 1, 2, "manual", "evt-1", ttl=60) is True
    assert any("test" in key for key in provider.values)
    assert any("live" in key for key in provider.values)


@pytest.mark.asyncio
async def test_concurrent_cache_claim_has_one_winner() -> None:
    cache = AutomationCache(MemoryCache())
    results = await asyncio.gather(
        *(cache.claim_event("live", 1, 2, "webhook", "evt-1", ttl=60) for _ in range(20))
    )
    assert results.count(True) == 1


@pytest.mark.asyncio
async def test_redis_provider_uses_atomic_primitives() -> None:
    client = AsyncMock()
    client.set.return_value = True
    client.eval.return_value = 1
    provider = RedisProvider(client, prefix="cache")

    assert await provider.set_if_absent("event", "payload", ttl=30) is True
    assert client.set.await_args.kwargs == {"ex": 30, "nx": True}
    assert await provider.delete_if_value("lock", "worker-a") is True
    assert client.eval.await_args.args[1] == 1
    assert client.eval.await_args.args[2] == "cache:lock"
    assert client.eval.await_args.args[3] == '"worker-a"'


@pytest.mark.asyncio
async def test_distributed_redis_claim_with_independent_clients() -> None:
    if os.getenv("AUTOMATIONS_RUN_REDIS_TESTS") != "1":
        pytest.skip("prueba Redis distribuida opt-in")
    url = os.getenv("REDIS_URL")
    if not url:
        pytest.skip("REDIS_URL no configurado")

    from redis.asyncio import Redis
    from redis.exceptions import RedisError

    first_client = Redis.from_url(url)
    second_client = Redis.from_url(url)
    prefix = f"test:automations:{id(first_client)}"
    first = AutomationCache(RedisProvider(first_client, prefix=prefix))
    second = AutomationCache(RedisProvider(second_client, prefix=prefix))
    try:
        results = await asyncio.gather(
            first.claim_event("live", 1, 2, "webhook", "evt-1", ttl=60),
            second.claim_event("live", 1, 2, "webhook", "evt-1", ttl=60),
        )
        assert results.count(True) == 1
    except (RedisError, OSError, TimeoutError) as exc:
        pytest.skip(f"Redis no disponible: {exc}")
    finally:
        try:
            await first_client.delete(
                f"{prefix}:automation:idempotency:live:1:2:webhook:evt-1"
            )
        except RedisError:
            pass
        await first_client.aclose()
        await second_client.aclose()
