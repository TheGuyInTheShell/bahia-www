from core.lib.base.cache_provider import CacheProvider


class AutomationCache:
    def __init__(self, provider: CacheProvider) -> None:
        self._provider = provider

    async def claim_event(
        self,
        mode: str,
        automation_id: int,
        version_id: int,
        trigger_id: str,
        event_key: str,
        ttl: int,
    ) -> bool:
        key = (
            f"automation:idempotency:{mode}:{automation_id}:{version_id}:"
            f"{trigger_id}:{event_key}"
        )
        return await self._provider.set_if_absent(key, event_key, ttl=ttl)

    async def acquire_lock(self, execution_id: str, owner: str, ttl: int) -> bool:
        return await self._provider.set_if_absent(
            f"automation:lock:{execution_id}",
            owner,
            ttl=ttl,
        )

    async def release_lock(self, execution_id: str, owner: str) -> bool:
        return await self._provider.delete_if_value(
            f"automation:lock:{execution_id}",
            owner,
        )
