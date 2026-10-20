import pytest
from dependency_injector import providers

from core.lib.decorators.services import Services
from core.lib.register.container import container, register, reset, resolve
from core.lib.register.service import Service


class DummyService(Service):
    def ping(self) -> str:
        return "pong"


class OtherService(Service):
    pass


class FakeService(Service):
    def ping(self) -> str:
        return "fake"


def test_injects_service_by_class_name():
    @Services(DummyService)
    class Consumer:
        DummyService: DummyService

    consumer = Consumer()
    assert isinstance(consumer.DummyService, DummyService)
    assert consumer.DummyService.ping() == "pong"


def test_service_is_a_singleton_shared_by_consumers():
    @Services(DummyService, OtherService)
    class First:
        DummyService: DummyService
        OtherService: OtherService

    @Services(DummyService)
    class Second:
        DummyService: DummyService

    assert First().DummyService is Second().DummyService
    assert First().DummyService is resolve(DummyService)
    assert First().OtherService is resolve(OtherService)


def test_preserves_original_init():
    calls = []

    @Services(DummyService)
    class WithInit:
        def __init__(self):
            calls.append("original")

    WithInit()
    assert calls == ["original"]


def test_provider_is_registered_once_in_the_container():
    provider = register(DummyService)
    assert register(DummyService) is provider
    assert container.providers["DummyService"] is provider
    assert provider.cls is DummyService


def test_reset_drops_retained_instances():
    first = resolve(DummyService)
    assert resolve(DummyService) is first

    reset()

    assert resolve(DummyService) is not first


def test_container_override_replaces_injected_instance():
    fake = FakeService()
    container.DummyService.override(providers.Object(fake))
    try:
        @Services(DummyService)
        class Consumer:
            DummyService: DummyService

        assert Consumer().DummyService is fake
    finally:
        container.DummyService.reset_override()


def test_homonymous_class_raises_instead_of_silently_overwriting():
    first = type("CollisionService", (Service,), {})
    second = type("CollisionService", (Service,), {})

    register(first)

    with pytest.raises(TypeError, match="name collision"):
        register(second)