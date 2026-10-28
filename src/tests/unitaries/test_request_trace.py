"""Registro de peticiones: qué cliente llama, con qué host y con qué estado."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config.settings import settings
from core.lib.debug import RequestTraceMiddleware, current_correlation


def build_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware)

    @app.get("/api/v1/health/")
    async def health():
        return {"status": "healthy"}

    @app.get("/correlation")
    async def correlation():
        return {"correlation": current_correlation()}

    return TestClient(app)


def request_messages(messages: list[str]) -> list[str]:
    return [
        message
        for message in messages
        if "request_trace" in message or "debug_trace request" in message
    ]


def test_missing_route_is_logged_without_debug(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", False)
    client = build_client()

    response = client.get(
        "/health",
        headers={
            "host": "api.example",
            "user-agent": "probe/1.0",
            "x-forwarded-for": "203.0.113.9",
        },
    )

    assert response.status_code == 404
    [message] = request_messages(debug_messages)
    assert '"path": "/health"' in message
    assert '"host": "api.example"' in message
    assert '"forwarded_for": "203.0.113.9"' in message
    assert '"user_agent": "probe/1.0"' in message
    assert '"status": 404' in message


def test_health_without_trailing_slash_is_logged(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", False)
    client = build_client()

    response = client.get("/api/v1/health", follow_redirects=False)

    assert response.status_code == 307
    [message] = request_messages(debug_messages)
    assert '"path": "/api/v1/health"' in message
    assert '"status": 307' in message


def test_successful_health_is_silent_without_debug(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", False)
    client = build_client()

    response = client.get("/api/v1/health/")

    assert response.status_code == 200
    assert request_messages(debug_messages) == []


def test_every_request_is_logged_with_debug(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    client = build_client()

    client.get("/api/v1/health/", headers={"user-agent": "probe/1.0"})

    [message] = request_messages(debug_messages)
    assert "debug_trace request" in message
    assert '"path": "/api/v1/health/"' in message
    assert '"status": 200' in message


def test_correlation_header_is_kept_for_the_request(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", False)
    client = build_client()

    response = client.get(
        "/correlation",
        headers={"X-Correlation-Id": "corr-123"},
    )

    assert response.json() == {"correlation": "corr-123"}


def test_exception_is_logged_as_server_error(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", False)
    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware)

    @app.get("/api/v1/health/boom")
    async def boom():
        raise RuntimeError("boom")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/api/v1/health/boom")

    assert response.status_code == 500
    [message] = request_messages(debug_messages)
    assert '"status": 500' in message
    assert '"error": "RuntimeError"' in message
