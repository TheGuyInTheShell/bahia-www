import pytest

from core.lib.decorators.repositories import Repositories
from core.lib.register.container import container
from core.lib.register.repository import Repository
from core.lib.register.service import Service


class DummyRepository(Repository):
    def ping(self) -> str:
        return "pong"


class NotARepository:
    pass


def test_injects_repository_by_class_name():
    @Repositories(DummyRepository)
    class Consumer:
        DummyRepository: DummyRepository

    consumer = Consumer()
    assert isinstance(consumer.DummyRepository, DummyRepository)
    assert consumer.DummyRepository.ping() == "pong"


def test_repository_is_a_singleton_shared_by_consumers():
    @Repositories(DummyRepository)
    class First:
        DummyRepository: DummyRepository

    @Repositories(DummyRepository)
    class Second:
        DummyRepository: DummyRepository

    assert First().DummyRepository is Second().DummyRepository
    assert container.providers["DummyRepository"].cls is DummyRepository


def test_rejects_non_repository_at_decoration_time():
    with pytest.raises(TypeError, match="only accepts subclasses of Repository"):
        @Repositories(NotARepository)
        class Bad:
            pass


def test_preserves_original_init():
    calls = []

    @Repositories(DummyRepository)
    class WithInit:
        def __init__(self):
            calls.append("original")

    WithInit()
    assert calls == ["original"]
