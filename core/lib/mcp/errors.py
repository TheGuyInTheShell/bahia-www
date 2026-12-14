"""Domain-error envelope shared by MCP tool controllers."""

from typing import Literal, TypedDict

from core.lib.decorators.exceptions import BaseError


class McpErrorResult(TypedDict):
    status: Literal["error"]
    code: str
    message: str
    status_code: int


def mcp_error(error: BaseError) -> McpErrorResult:
    """Return the error's fields without translating codes into statuses."""
    return {
        "status": "error",
        "code": error.code,
        "message": error.message,
        "status_code": error.status_code,
    }
