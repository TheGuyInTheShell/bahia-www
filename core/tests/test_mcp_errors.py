"""The shared MCP domain-error envelope and its controller consumers."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from core.lib.decorators.exceptions import BaseError


class DomainError(BaseError):
    code = "SAMPLE_ERROR"
    message = "No se pudo completar la operación."
    status_code = 409


@pytest.mark.parametrize("status_code", [400, 403, 409, 429, 503])
def test_mcp_error_forwards_the_error_fields_without_mapping(status_code):
    from core.lib.mcp.errors import mcp_error

    error = DomainError(message="Mensaje específico", code="CUSTOM_ERROR")
    error.status_code = status_code

    assert mcp_error(error) == {
        "status": "error",
        "code": "CUSTOM_ERROR",
        "message": "Mensaje específico",
        "status_code": status_code,
    }
    assert error.message == "Mensaje específico"
    assert error.code == "CUSTOM_ERROR"


class FakeSession:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *_):
        return None


@pytest.mark.parametrize("tool", ["context", "search", "find", "get"])
def test_knowledge_tools_keep_their_unwrapped_output_schema(tool):
    from fastmcp import FastMCP
    from src.mcp.knowledge.controller import KnowledgeMCP

    server = FastMCP("schema-test")
    controller = object.__new__(KnowledgeMCP)
    server.tool(name=tool)(getattr(controller, tool))
    tools = asyncio.run(server.get_tools())

    schema = tools[tool].output_schema
    assert schema is not None
    assert not schema.get("x-fastmcp-wrap-result")


@pytest.mark.parametrize("tool", ["context", "search", "find", "get"])
def test_knowledge_tools_use_the_shared_domain_error_contract(tool):
    from src.mcp.knowledge.controller import KnowledgeMCP
    from src.modules.documents.search.schemas import KnowledgeGetItemInput

    error = DomainError()
    controller = object.__new__(KnowledgeMCP)
    arguments = {
        "context": {},
        "search": {"query": "test"},
        "find": {"query": "test"},
        "get": {"items": [KnowledgeGetItemInput(reference="test-ref")]},
    }
    with (
        patch("src.mcp.knowledge.controller.SessionAsync", FakeSession),
        patch.multiple(
            controller,
            _allowed_areas=AsyncMock(return_value=set()),
            _access_version=AsyncMock(return_value="version"),
            KnowledgeAreaService=SimpleNamespace(
                get_context=AsyncMock(return_value=(None, error)),
            ),
            KnowledgeSearchService=SimpleNamespace(
                guided_search=AsyncMock(return_value=(None, error)),
                get=AsyncMock(return_value=(None, error)),
            ),
            KnowledgeFindService=SimpleNamespace(
                find=AsyncMock(return_value=(None, error)),
            ),
            create=True,
        ),
    ):
        result = asyncio.run(getattr(controller, tool)(**arguments[tool]))

    assert result == {
        "status": "error",
        "code": error.code,
        "message": error.message,
        "status_code": error.status_code,
    }
