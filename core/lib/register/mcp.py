"""Tool controllers belonging to explicitly configured MCP servers."""

from typing import ClassVar, TypedDict

from fastmcp import FastMCP
from fastapi import FastAPI


class MCPServerConfig(TypedDict):
    name: str
    path: str


class MCP:
    """A tool controller bound to a server created by ``auto_router_mcp``."""

    mcp_server: ClassVar[str]

    def __init__(
        self,
        app: FastAPI,
        endpoint: str,
        controllers_path: str,
        mcp: FastMCP,
    ) -> None:
        self.app = app
        self.endpoint = endpoint
        self.controllers_path = controllers_path
        self.mcp = mcp
