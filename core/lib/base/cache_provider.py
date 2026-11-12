import inspect
from abc import ABC, abstractmethod
from typing import Any, Awaitable, Callable, Optional, TypeVar, Union

T = TypeVar('T')


class CacheProvider(ABC):
    """
    Abstract base class for all cache providers.
    Any cache driver (Redis, Memcached, etc.) must implement this contract.
    """

    @abstractmethod
    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        ...

    @abstractmethod
    async def set_if_absent(self, key: str, value: Any, ttl: int | None = None) -> bool:
        ...

    @abstractmethod
    async def get(self, key: str) -> Optional[Any]:
        ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        ...

    @abstractmethod
    async def delete_if_value(self, key: str, value: Any) -> bool:
        ...

    @abstractmethod
    async def exists(self, key: str) -> bool:
        ...

    @abstractmethod
    async def clear(self) -> None:
        ...

    @abstractmethod
    async def remember(
        self,
        key: str,
        ttl: int,
        callback: Callable[[], Union[T, Awaitable[T]]],
    ) -> T:
        ...

    @abstractmethod
    async def flush_pattern(self, pattern: str) -> int:
        ...


class NoOpCacheProvider(CacheProvider):
    """Cache provider used when no external cache driver is available."""

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        return None

    async def set_if_absent(
        self, key: str, value: Any, ttl: int | None = None
    ) -> bool:
        return False

    async def get(self, key: str) -> Optional[Any]:
        return None

    async def delete(self, key: str) -> None:
        return None

    async def delete_if_value(self, key: str, value: Any) -> bool:
        return False

    async def exists(self, key: str) -> bool:
        return False

    async def clear(self) -> None:
        return None

    async def remember(
        self,
        key: str,
        ttl: int,
        callback: Callable[[], Union[T, Awaitable[T]]],
    ) -> T:
        result = callback()
        if inspect.isawaitable(result):
            return await result
        return result

    async def flush_pattern(self, pattern: str) -> int:
        return 0
