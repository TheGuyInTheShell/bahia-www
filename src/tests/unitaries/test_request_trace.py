"""Registro de peticiones: qué cliente llama, con qué host y con qué estado."""

import json

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse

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


def test_mcp_failures_log_safe_protocol_diagnostics(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware)

    @app.api_route("/mcp/", methods=["POST", "DELETE"])
    async def mcp(request: Request):
        if request.method == "DELETE":
            return JSONResponse(
                {"error": "invalid_token", "error_description": "Authentication required"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
            )
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": "server-error",
                "error": {"code": -32700, "message": "Parse error: private request data"},
            },
            status_code=400,
        )

    client = TestClient(app)
    client.post(
        "/mcp/",
        headers={
            "Authorization": "Bearer secret-token",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-06-18",
        },
        content="{}",
    )
    client.delete("/mcp/")

    messages = request_messages(debug_messages)
    assert any('"mcp_failure": "json_parse_error"' in message for message in messages)
    assert any('"mcp_failure": "bearer_token_missing"' in message for message in messages)
    assert all("secret-token" not in message for message in messages)
    assert all("private request data" not in message for message in messages)


@pytest.mark.parametrize("sse", [False, True])
def test_mcp_handshake_logs_validated_result_without_payloads(
    debug_messages, monkeypatch, sse
):
    from fastapi.responses import Response

    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware)

    @app.post("/mcp/")
    async def mcp(request: Request):
        message = await request.json()
        result = (
            {
                "protocolVersion": "2025-11-25",
                "serverInfo": {"name": "KnowledgeMCP", "version": "test"},
                "capabilities": {},
                "instructions": "private instructions",
            }
            if message["method"] == "initialize"
            else {
                "tools": [
                    {
                        "name": "context",
                        "description": "private description",
                        "inputSchema": {"type": "object"},
                    }
                ]
            }
        )
        payload = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result})
        return Response(
            content=f"event: message\ndata: {payload}\n\n" if sse else payload,
            media_type="text/event-stream" if sse else "application/json",
        )

    client = TestClient(app)
    for method in ("initialize", "tools/list"):
        client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": method},
            headers={"Authorization": "Bearer private-token"},
        )

    messages = request_messages(debug_messages)
    assert any('"mcp_method": "initialize"' in message for message in messages)
    assert any('"mcp_method": "tools/list"' in message for message in messages)
    assert all('"mcp_rpc_success": true' in message for message in messages)
    assert any('"mcp_server_name": "KnowledgeMCP"' in message for message in messages)
    assert any('"mcp_tool_count": 1' in message for message in messages)
    assert all("private" not in message for message in messages)


def test_mcp_http_success_does_not_hide_rpc_error(debug_messages, monkeypatch):
    monkeypatch.setattr(settings, "DEBUG_TRACE", True)
    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware)

    @app.post("/mcp/")
    async def mcp(request: Request):
        message = await request.json()
        return JSONResponse(
            {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32603}}
        )

    TestClient(app).post(
        "/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    )
    [message] = request_messages(debug_messages)
    assert '"status": 200' in message
    assert '"mcp_rpc_success": false' in message


@pytest.mark.parametrize(
    "request_body,response_body",
    [
        (b"not-json", b"{}"),
        (b"[]", b"{}"),
        (b'{"jsonrpc":"2.0","id":1,"method":[]}', b"{}"),
        (
            b'{"jsonrpc":"2.0","id":1,"method":"initialize"}',
            b'{"jsonrpc":"2.0","id":2,"result":{}}',
        ),
        (
            b'{"jsonrpc":"2.0","id":1,"method":"initialize"}',
            b'{"jsonrpc":"2.0","id":1,"result":{}}',
        ),
    ],
)
def test_mcp_diagnostics_do_not_confirm_invalid_or_unmatched_results(
    request_body, response_body
):
    from core.lib.debug.middleware import _mcp_handshake_fields

    fields = _mcp_handshake_fields(request_body, response_body)
    assert fields.get("mcp_rpc_success") is not True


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
