import asyncio
import importlib
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from core.lib.decorators.mcp import Tool
from core.lib.register.mcp import MCP, MCPServerConfig

mcp_registry = importlib.import_module("core.lib.register.auto_router_mcp")
SERVERS: dict[str, MCPServerConfig] = {
    "bahia": {"name": "BahiaMCP", "path": "/mcp/"},
}


def test_mcp_server_uses_one_generic_endpoint() -> None:
    from fastapi import FastAPI
    from fastmcp.server.auth.providers.jwt import JWTVerifier

    app = FastAPI()
    mcp_registry.auto_router_mcp(
        app,
        "src/mcp",
        auth=JWTVerifier(
            public_key="test-key",
            algorithm="HS256",
            base_url="http://localhost",
        ),
        servers=SERVERS,
    )

    assert any(getattr(route, "path", None) == "/mcp" for route in app.routes)


def test_mcp_transport_requires_auth_then_initializes_and_lists_tools() -> None:
    import jwt
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from fastmcp.server.auth.providers.jwt import JWTVerifier

    key = "isolated-mcp-transport-test-signing-key"
    app = FastAPI()
    mcp_registry.auto_router_mcp(
        app,
        "src/mcp",
        servers=SERVERS,
        auth=JWTVerifier(public_key=key, algorithm="HS256", base_url="http://testserver"),
    )
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "isolated-transport-test", "version": "1"},
        },
    }
    token = jwt.encode(
        {
            "sub": "test-user",
            "client_id": "bahia-gemini-test",
            "scope": "knowledge.documents.read",
            "exp": int(time.time()) + 60,
        },
        key,
        algorithm="HS256",
    )

    def result(response):
        assert response.status_code == 200
        if response.headers["content-type"].startswith("text/event-stream"):
            payload = json.loads(
                next(
                    line[5:]
                    for line in response.text.splitlines()
                    if line.startswith("data:")
                )
            )
        else:
            payload = response.json()
        assert "error" not in payload
        return payload["result"]

    with TestClient(app) as client:
        headers = {"Accept": "application/json, text/event-stream"}
        assert client.post("/mcp/", json=initialize, headers=headers).status_code == 401
        rejected = client.post(
            "/mcp/",
            json=initialize,
            headers={**headers, "Authorization": "Bearer invalid-test-token"},
        )
        assert rejected.status_code == 401

        headers["Authorization"] = f"Bearer {token}"
        response = client.post("/mcp/", json=initialize, headers=headers)
        initialized = result(response)
        assert initialized["serverInfo"]["name"] == "BahiaMCP"
        headers["MCP-Session-Id"] = response.headers["mcp-session-id"]
        headers["MCP-Protocol-Version"] = initialized["protocolVersion"]
        notified = client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            headers=headers,
        )
        assert notified.status_code == 202
        listed = result(
            client.post(
                "/mcp/",
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                headers=headers,
            )
        )
        assert {tool["name"] for tool in listed["tools"]} == {
            "context",
            "search",
            "find",
            "get",
            "workspace_list",
            "actor_list",
            "actor_create",
            "actor_update",
            "workspace_session_list",
            "workspace_session_open",
            "workspace_recipients",
            "workspace_messages",
            "workspace_message_send",
        }


def test_knowledge_controller_uses_registered_server_without_creating_another() -> None:
    from fastapi import FastAPI
    from fastmcp import FastMCP
    from fastmcp.server.auth.providers.jwt import JWTVerifier
    from src.mcp.knowledge.controller import KnowledgeMCP

    app = FastAPI()
    auth = JWTVerifier(public_key="test-key", algorithm="HS256")
    server = FastMCP(name="BahiaMCP", auth=auth)
    controller = object.__new__(KnowledgeMCP)
    with patch("core.lib.register.mcp.FastMCP") as fastmcp:
        MCP.__init__(controller, app, "/mcp", "src/mcp", server)

    fastmcp.assert_not_called()
    assert controller.mcp is server
    assert controller.mcp_server == "bahia"


def test_mcp_tool_decorator_records_public_name_and_description() -> None:
    class ExampleMCP(MCP):
        @Tool(name="search", description="Search global knowledge.")
        async def search(self, query: str) -> str:
            return query

    definitions = mcp_registry._extract_tool_definitions(ExampleMCP)

    assert [(tool.name, tool.description, tool.handler_name) for tool in definitions] == [
        ("search", "Search global knowledge.", "search")
    ]


def test_knowledge_mcp_exposes_all_global_knowledge_tools() -> None:
    from src.mcp.knowledge.controller import KnowledgeMCP

    definitions = mcp_registry._extract_tool_definitions(KnowledgeMCP)

    assert {tool.name for tool in definitions} == {
        "context",
        "search",
        "find",
        "get",
    }


def test_knowledge_mcp_context_returns_catalog_and_version() -> None:
    from src.modules.knowledge.area.schemas import (
        KnowledgeAreaContext,
        KnowledgeContext,
    )
    from src.mcp.knowledge.controller import KnowledgeMCP

    context = KnowledgeContext(
        version="sha256:abc123",
        areas=[
            KnowledgeAreaContext(
                category="definitions",
                slug="sistemas",
                title="Sistemas",
                description="Arquitectura y sistemas internos.",
            )
        ],
    )
    service = SimpleNamespace(
        get_context=AsyncMock(return_value=(context, None))
    )
    area_access_service = SimpleNamespace(
        list_allowed_area_keys=AsyncMock(
            return_value=({("definitions", "sistemas")}, None)
        ),
        get_access_version=AsyncMock(return_value=("sha256:access", None)),
    )
    request = SimpleNamespace(state=SimpleNamespace(mcp_role_id=7))
    controller = object.__new__(KnowledgeMCP)

    class FakeSession:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_):
            return None

    with (
        patch("src.mcp.knowledge.controller.SessionAsync", FakeSession),
        patch(
            "src.mcp.knowledge.controller.get_http_request",
            return_value=request,
        ),
        patch.multiple(
            controller,
            KnowledgeAreaService=service,
            RoleKnowledgeAreaService=area_access_service,
            _allowed_areas=AsyncMock(return_value={("definitions", "sistemas")}),
            _access_version=AsyncMock(return_value="sha256:access"),
            create=True,
        ),
    ):
        result = asyncio.run(controller.context())

    assert result == {
        "status": "ok",
        "version": "sha256:abc123",
        "areas": [
            {
                "category": "definitions",
                "slug": "sistemas",
                "title": "Sistemas",
                "description": "Arquitectura y sistemas internos.",
            }
        ],
    }
