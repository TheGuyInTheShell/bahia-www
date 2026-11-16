"""Trazas efímeras de una ejecución de comandos de Knowledge.

La traza es explícita, se liga a un usuario y a un run, y no escribe en el
logger. Sin bandera o sin contexto no se publica nada.
"""

import uuid

import pytest

from core.config.settings import settings
from core.lib import debug
from core.lib.debug import session_trace


@pytest.fixture
def published(monkeypatch):
    captured: list[dict] = []
    monkeypatch.setattr(session_trace, "_publish", captured.append)
    return captured


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)


def run_id() -> str:
    return str(uuid.uuid4())


def test_emit_is_silent_when_the_flag_is_off(published, monkeypatch):
    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", False)
    token = session_trace.bind_test_trace(7, run_id())
    try:
        session_trace.emit_test_trace("command.normalize.start", query="hola")
    finally:
        session_trace.reset_test_trace(token)

    assert published == []


def test_emit_is_silent_without_a_bound_context(enabled, published):
    session_trace.emit_test_trace("command.normalize.start", query="hola")

    assert published == []


def test_emit_publishes_a_user_and_run_scoped_event(enabled, published):
    rid = run_id()
    token = session_trace.bind_test_trace(7, rid)
    try:
        session_trace.emit_test_trace(
            "command.normalize.start", query="hola", attempt=1
        )
    finally:
        session_trace.reset_test_trace(token)

    assert len(published) == 1
    payload = published[0]
    assert payload["user_id"] == 7
    assert payload["run_id"] == rid
    event = payload["data"]
    assert event["run_id"] == rid
    assert event["sequence"] == 1
    assert event["event"] == "command.normalize.start"
    assert event["data"] == {"query": "hola", "attempt": 1}
    assert event["occurred_at"]


def test_sequence_advances_per_event_in_the_same_context(enabled, published):
    token = session_trace.bind_test_trace(3, run_id())
    try:
        session_trace.emit_test_trace("first")
        session_trace.emit_test_trace("second")
    finally:
        session_trace.reset_test_trace(token)

    assert [item["data"]["sequence"] for item in published] == [1, 2]
    assert [item["data"]["event"] for item in published] == ["first", "second"]


def test_reset_stops_the_context(enabled, published):
    token = session_trace.bind_test_trace(3, run_id())
    session_trace.emit_test_trace("inside")
    session_trace.reset_test_trace(token)
    session_trace.emit_test_trace("outside")

    assert [item["data"]["event"] for item in published] == ["inside"]


def test_binding_requires_a_uuid_run_id():
    with pytest.raises(ValueError):
        session_trace.bind_test_trace(1, "not-a-uuid")


def test_trace_never_writes_to_the_logger(enabled, monkeypatch, debug_messages):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    token = session_trace.bind_test_trace(1, run_id())
    try:
        session_trace.emit_test_trace("command.normalize.start", prompt="texto")
    finally:
        session_trace.reset_test_trace(token)

    assert debug_messages == []


def test_unserializable_values_are_reduced_to_json(enabled, published):
    token = session_trace.bind_test_trace(1, run_id())
    try:
        session_trace.emit_test_trace("provider.response", payload={"set": {1}})
    finally:
        session_trace.reset_test_trace(token)

    assert published[0]["data"]["data"]["payload"]["set"] == "{1}"


def test_a_failing_publisher_does_not_break_the_command(enabled, monkeypatch):
    def explode(_payload):
        raise RuntimeError("publisher down")

    monkeypatch.setattr(session_trace, "_publish", explode)
    token = session_trace.bind_test_trace(1, run_id())
    try:
        session_trace.emit_test_trace("command.normalize.start")
    finally:
        session_trace.reset_test_trace(token)


def test_existing_debug_trace_remains_separate():
    assert debug.trace is not session_trace.emit_test_trace
