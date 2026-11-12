import pytest
from fastapi import FastAPI
from starlette.requests import Request

from core.lib.base.cache_provider import NoOpCacheProvider
from core.lib.dependencies.cache import get_cache


@pytest.fixture
def no_op_cache():
    return NoOpCacheProvider()


@pytest.mark.asyncio
async def test_no_op_cache_misses_and_ignores_mutations(no_op_cache):
    assert await no_op_cache.get("key") is None
    assert await no_op_cache.set("key", "value") is None
    assert await no_op_cache.get("key") is None
    assert await no_op_cache.delete("key") is None
    assert await no_op_cache.delete_if_value("key", "value") is False
    assert await no_op_cache.clear() is None


@pytest.mark.asyncio
async def test_no_op_cache_does_not_claim_atomic_writes(no_op_cache):
    assert await no_op_cache.set_if_absent("lock", "owner") is False


@pytest.mark.asyncio
async def test_no_op_cache_never_reports_existing_entries(no_op_cache):
    assert await no_op_cache.exists("key") is False
    assert await no_op_cache.flush_pattern("prefix:*") == 0


@pytest.mark.asyncio
async def test_no_op_cache_remember_returns_sync_callback_result(no_op_cache):
    result = await no_op_cache.remember("key", 30, lambda: "computed")

    assert result == "computed"


@pytest.mark.asyncio
async def test_no_op_cache_remember_returns_async_callback_result(no_op_cache):
    async def compute():
        return "computed asynchronously"

    result = await no_op_cache.remember("key", 30, compute)

    assert result == "computed asynchronously"


@pytest.mark.asyncio
async def test_get_cache_installs_no_op_provider_and_warns_once(caplog):
    app = FastAPI()
    request = Request(
        {
            "type": "http",
            "app": app,
            "headers": [],
            "method": "GET",
            "path": "/",
            "query_string": b"",
            "server": ("test", 80),
            "client": ("test", 1),
            "scheme": "http",
        }
    )

    first = await get_cache(request)
    second = await get_cache(request)

    assert isinstance(first, NoOpCacheProvider)
    assert second is first
    assert app.state.CACHE is first
    warning_records = [
        record for record in caplog.records if "sin caché" in record.getMessage()
    ]
    assert len(warning_records) == 1
