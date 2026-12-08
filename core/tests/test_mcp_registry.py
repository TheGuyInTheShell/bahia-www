import importlib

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


def test_mcp_tool_decorator_records_public_name_and_description() -> None:
    class KnowledgeMCP(MCP):
        @Tool(name="search", description="Search global knowledge.")
        async def search(self, query: str) -> str:
            return query

    definitions = mcp_registry._extract_tool_definitions(KnowledgeMCP)

    assert [(tool.name, tool.description, tool.handler_name) for tool in definitions] == [
        ("search", "Search global knowledge.", "search")
    ]


def test_knowledge_mcp_exposes_search_find_and_batch_get_tools() -> None:
    from src.mcp.knowledge.controller import KnowledgeMCP

    definitions = mcp_registry._extract_tool_definitions(KnowledgeMCP)

    assert {tool.name for tool in definitions} == {"search", "find", "get"}
