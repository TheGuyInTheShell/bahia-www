"""Socket de trazas: el usuario sale de la sesión JWT, no del payload.

Cada run tiene su propia sala; un evento solo se entrega a la sala del
usuario autenticado que se suscribió a ese run.
"""

import uuid
from unittest.mock import AsyncMock

import pytest

from core.config.settings import settings
from core.security.shield.socket import bind_session, cleanup_session


NAMESPACE = "/knowledge_traces"
SID = "sid-traces"


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)


@pytest.fixture
def session():
    bind_session(NAMESPACE, SID, {"id": 7, "role": 1})
    yield
    cleanup_session(NAMESPACE, SID)


def build_socket():
    from src.sockets.knowledge_traces.socket import KnowledgeTracesEvents

    socket = KnowledgeTracesEvents.__new__(KnowledgeTracesEvents)
    socket.sio = AsyncMock()
    socket.namespace = NAMESPACE
    socket.enter_room = AsyncMock()
    socket.emit_room = AsyncMock()
    return socket


@pytest.mark.asyncio
async def test_subscribe_uses_the_authenticated_user_and_acknowledges(
    enabled, session
):
    socket = build_socket()
    rid = str(uuid.uuid4())

    result = await socket.subscribe(SID, {"run_id": rid, "user_id": 999})

    assert result is True
    socket.enter_room.assert_awaited_once_with(SID, f"knowledge-trace:7:{rid}")
    socket.sio.emit.assert_awaited_once_with(
        event="trace.subscribed",
        data={"run_id": rid},
        room=SID,
        namespace=NAMESPACE,
    )


@pytest.mark.asyncio
async def test_subscribe_rejects_a_missing_session(enabled):
    socket = build_socket()

    result = await socket.subscribe("ghost", {"run_id": str(uuid.uuid4())})

    assert result is None
    socket.enter_room.assert_not_awaited()
    assert socket.sio.emit.await_args.kwargs["event"] == "socket_error"
    assert socket.sio.emit.await_args.kwargs["data"]["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_subscribe_rejects_a_malformed_run_id(enabled, session):
    socket = build_socket()

    result = await socket.subscribe(SID, {"run_id": "not-a-uuid"})

    assert result is None
    socket.enter_room.assert_not_awaited()
    assert socket.sio.emit.await_args.kwargs["data"]["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_subscribe_is_rejected_when_trace_is_disabled(session, monkeypatch):
    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", False)
    socket = build_socket()

    result = await socket.subscribe(SID, {"run_id": str(uuid.uuid4())})

    assert result is None
    socket.enter_room.assert_not_awaited()
    assert socket.sio.emit.await_args.kwargs["data"]["code"] == "trace_disabled"


@pytest.mark.asyncio
async def test_publish_targets_only_the_run_room(enabled):
    socket = build_socket()
    rid = str(uuid.uuid4())
    event = {
        "run_id": rid,
        "sequence": 4,
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "event": "synthesis.response",
        "data": {"answer": "hola"},
    }

    await socket.publish({"user_id": 7, "run_id": rid, "data": event})

    socket.emit_room.assert_awaited_once_with(
        f"knowledge-trace:7:{rid}", "trace.event", event
    )


@pytest.mark.asyncio
async def test_publish_ignores_malformed_payloads(enabled):
    socket = build_socket()

    await socket.publish(None)
    await socket.publish({"user_id": 7, "run_id": "nope", "data": {}})
    await socket.publish({"user_id": None, "run_id": str(uuid.uuid4()), "data": {}})

    socket.emit_room.assert_not_awaited()
