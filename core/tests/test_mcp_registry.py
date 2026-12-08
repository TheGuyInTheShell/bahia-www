import importlib

from core.lib.decorators.mcp import Tool
from core.lib.register.mcp import MCP

mcp_registry = importlib.import_module("core.lib.register.auto_router_mcp")


def test_mcp_route_uses_nested_directory_names() -> None:
    assert mcp_registry._compute_mcp_route(
        "src/mcp/knowledge/contributions", "src/mcp", "/mcp"
    ) == "/mcp/knowledge/contributions"


def test_mcp_tool_decorator_records_public_name_and_description() -> None:
    class KnowledgeMCP(MCP):
        @Tool(name="search", description="Search global knowledge.")
        async def search(self, query: str) -> str:
            return query

    definitions = mcp_registry._extract_tool_definitions(KnowledgeMCP)

    assert [(tool.name, tool.description, tool.handler_name) for tool in definitions] == [
        ("search", "Search global knowledge.", "search")
    ]
