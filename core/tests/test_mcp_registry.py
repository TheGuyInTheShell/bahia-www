import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from core.lib.decorators.mcp import Tool
from core.lib.register.mcp import MCP

mcp_registry = importlib.import_module("core.lib.register.auto_router_mcp")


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
        prefix="/mcp",
    )

    assert any(getattr(route, "path", None) == "/mcp" for route in app.routes)


def test_knowledge_mcp_advertises_knowledge_mcp_server_name() -> None:
    from src.mcp.knowledge.controller import KnowledgeMCP

    app = object()
    auth = object()
    controller = object.__new__(KnowledgeMCP)
    with patch("core.lib.register.mcp.FastMCP") as fastmcp:
        MCP.__init__(controller, app, "/mcp", "src/mcp", auth)

    fastmcp.assert_called_once_with(name="KnowledgeMCP", auth=auth)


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
    ):
        result = asyncio.run(
            KnowledgeMCP.context(
                SimpleNamespace(
                    KnowledgeAreaService=service,
                    RoleKnowledgeAreaService=area_access_service,
                    _allowed_areas=AsyncMock(
                        return_value={("definitions", "sistemas")}
                    ),
                    _access_version=AsyncMock(return_value="sha256:access"),
                )
            )
        )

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
