"""Base class for FastMCP controllers mounted in the FastAPI application."""

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from fastapi import FastAPI


class MCP:
    """An endpoint-specific MCP server.

    Controllers are instantiated by ``auto_router_mcp`` with an explicit
    authentication provider; anonymous servers are not supported.
    """

    def __init__(
        self,
        app: FastAPI,
        endpoint: str,
        controllers_path: str,
        auth: AuthProvider,
    ) -> None:
        self.app = app
        self.endpoint = endpoint
        self.controllers_path = controllers_path
        self.mcp = FastMCP(name=type(self).__name__, auth=auth)
