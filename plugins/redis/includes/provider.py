import asyncio
import json
from typing import Any, Awaitable, Callable, Optional, TypeVar, Union, cast

from redis.asyncio import Redis

from core.lib.base.cache_provider import CacheProvider

T = TypeVar("T")


class RedisProvider(CacheProvider):
    """
    Redis-backed implementation of CacheProvider.
    Receives an already-connected aioredis client; does NOT own the connection lifecycle.
    """

    def __init__(self, client: Redis, prefix: str = "cache") -> None:
        self._client = client
        self._prefix = prefix

    def _key(self, name: str) -> str:
        return f"{self._prefix}:{name}"

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        await self._client.setex(
            self._key(key),
            ttl,
            json.dumps(value, default=str),
        )

    async def set_if_absent(self, key: str, value: Any, ttl: int | None = None) -> bool:
        name = self._key(key)
        payload = json.dumps(value, default=str)
        if ttl is None:
            result = await self._client.set(name, payload, nx=True)
        else:
            result = await self._client.set(name, payload, ex=ttl, nx=True)
        return bool(result)

    async def get(self, key: str) -> Optional[Any]:
        raw = await self._client.get(self._key(key))
        if raw is not None:
            return json.loads(raw)
        return None

    async def delete(self, key: str) -> None:
        await self._client.delete(self._key(key))

    async def delete_if_value(self, key: str, value: Any) -> bool:
        result = await self._client.eval(
            "if redis.call('get', KEYS[1]) == ARGV[1] "
            "then return redis.call('del', KEYS[1]) else return 0 end",
            1,
            self._key(key),
            json.dumps(value, default=str),
        )
        return bool(result)

    async def exists(self, key: str) -> bool:
        return (await self._client.exists(self._key(key))) > 0

    async def clear(self) -> None:
        await self._client.flushdb()

    async def remember(
        self,
        key: str,
        ttl: int,
        callback: Callable[[], Union[T, Awaitable[T]]],
    ) -> T:
        cached = await self.get(key)
        if cached is not None:
            return cast(T, cached)

        import inspect

        result = callback()
        if inspect.isawaitable(result):
            result = await result

        await self.set(key, result, ttl or 300)
        return cast(T, result)

    async def flush_pattern(self, pattern: str) -> int:
        cursor: int = 0
        deleted: int = 0
        full_pattern = self._key(pattern)
        while True:
            cursor, keys = await self._client.scan(
                cursor,
                match=full_pattern,
                count=100,
            )
            if keys:
                deleted += await self._client.delete(*keys)
            if cursor == 0:
                break
        return deleted
