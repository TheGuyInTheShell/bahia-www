import pytest
from fastapi import FastAPI

from core.lib.base.cache_provider import NoOpCacheProvider
from core.lib.register import plugin_loader


@pytest.fixture
def stub_plugin_lifecycle(monkeypatch):
    class Event:
        def run(self, **kwargs):
            return None

    monkeypatch.setattr(
        plugin_loader.ChannelEvent,
        "emit_to",
        lambda self, event_name: Event(),
    )

    import core.database

    async def ping_database():
        return None

    async def register_app(app):
        return None

    monkeypatch.setattr(core.database, "ping_database", ping_database)

    import fastapi_injectable

    monkeypatch.setattr(fastapi_injectable, "register_app", register_app)


@pytest.mark.asyncio
async def test_plugin_lifespan_uses_no_op_cache_and_warns_when_no_plugin_registers(
    monkeypatch, caplog, stub_plugin_lifecycle
):
    app = FastAPI()
    cache_seen_during_init = []

    class Plugin:
        async def init(self):
            cache_seen_during_init.append(getattr(app.state, "CACHE", None))

        async def terminate(self):
            return None

    monkeypatch.setattr(plugin_loader, "_load_plugins", lambda _app: [Plugin()])

    async with plugin_loader.plugin_lifespan(app):
        assert isinstance(getattr(app.state, "CACHE", None), NoOpCacheProvider)

    assert len(cache_seen_during_init) == 1
    assert isinstance(cache_seen_during_init[0], NoOpCacheProvider)
    warning_records = [
        record for record in caplog.records if "caché desconectada" in record.getMessage()
    ]
    assert len(warning_records) == 1


@pytest.mark.asyncio
async def test_plugin_lifespan_does_not_warn_when_plugin_registers_cache(
    monkeypatch, caplog, stub_plugin_lifecycle
):
    app = FastAPI()
    registered_cache = object()

    class Plugin:
        async def init(self):
            app.state.CACHE = registered_cache

        async def terminate(self):
            return None

    monkeypatch.setattr(plugin_loader, "_load_plugins", lambda _app: [Plugin()])

    async with plugin_loader.plugin_lifespan(app):
        assert app.state.CACHE is registered_cache

    warning_records = [
        record for record in caplog.records if "caché desconectada" in record.getMessage()
    ]
    assert warning_records == []
