"""Recursively register FastMCP controllers as mounted FastAPI endpoints."""

from __future__ import annotations

import inspect
import os
import warnings
from contextlib import AsyncExitStack, asynccontextmanager
from functools import wraps
from importlib import import_module
from typing import Any

from fastapi import FastAPI
from fastmcp.server.auth import AuthProvider
from fastmcp.server.dependencies import get_http_request
from starlette.types import ASGIApp

from core.lib.decorators.mcp import ToolDefinition
from core.lib.register.mcp import MCP
from core.security.shield import Shield

_IGNORED_DIRECTORIES = frozenset(
    {
        "__pycache__",
        ".git",
        ".mypy_cache",
        "node_modules",
        "schemas",
        "services",
        "models",
        "types",
        "utils",
        "middlewares",
        "dependencies",
    }
)


def _compute_mcp_route(directory_path: str, base_path: str, prefix: str) -> str:
    directory = directory_path.replace("\\", "/").rstrip("/")
    base = base_path.replace("\\", "/").rstrip("/")
    relative = os.path.relpath(directory, base).replace("\\", "/")
    if relative == ".." or relative.startswith("../"):
        raise ValueError(f"MCP controller path is outside {base}.")
    if not relative:
        raise ValueError("Each MCP endpoint must live in a named subdirectory.")
    return f"{prefix.rstrip('/')}/{relative}"


def _extract_tool_definitions(controller_class: type[MCP]) -> list[ToolDefinition]:
    definitions = [
        definition
        for name in dir(controller_class)
        if not name.startswith("_")
        for definition in [getattr(getattr(controller_class, name), "__mcp_tool__", None)]
        if isinstance(definition, ToolDefinition)
    ]
    names = [definition.name for definition in definitions]
    if len(names) != len(set(names)):
        raise ValueError(f"Duplicate MCP tool name in {controller_class.__name__}.")
    return definitions


def _find_mcp_classes(module: Any) -> list[type[MCP]]:
    return [
        cls
        for _, cls in inspect.getmembers(module, inspect.isclass)
        if cls is not MCP and issubclass(cls, MCP) and cls.__module__ == module.__name__
    ]


def _shielded_handler(handler: Any) -> Any:
    if not getattr(handler, "__shield_permissions__", None):
        raise ValueError(
            f"MCP tool {handler.__qualname__} must declare @Shield.need."
        )

    @wraps(handler)
    async def guarded(*args: Any, **kwargs: Any) -> Any:
        await Shield.authorize(handler, get_http_request())
        return await handler(*args, **kwargs)

    return guarded


def auto_router_mcp(
    app: FastAPI,
    controllers_path: str,
    *,
    auth: AuthProvider,
    prefix: str = "/mcp",
) -> FastAPI:
    """Mount one authenticated FastMCP ASGI endpoint per controller directory."""
    base = controllers_path.replace("\\", "/").rstrip("/")
    mounted: list[tuple[str, ASGIApp]] = []
    routes: set[str] = set()

    for root, directories, files in os.walk(base):
        directories[:] = sorted(
            directory for directory in directories if directory not in _IGNORED_DIRECTORIES
        )
        root = root.replace("\\", "/").rstrip("/")
        if "controller.py" not in files:
            if root != base:
                warnings.warn(f"MCP controller.py missing under {root}", stacklevel=2)
            continue

        module_name = f"{root.replace('/', '.')}.controller"
        route = _compute_mcp_route(root, base, prefix)
        if route in routes:
            raise ValueError(f"Duplicate MCP endpoint: {route}")
        routes.add(route)

        module = import_module(module_name)
        controllers = _find_mcp_classes(module)
        if not controllers:
            raise ValueError(f"{module_name} must define a class inheriting from MCP.")
        if len(controllers) != 1:
            raise ValueError(f"{module_name} must define exactly one MCP controller.")

        controller_class = controllers[0]
        if not getattr(controller_class, "__shield_context_marker__", False):
            raise ValueError(
                f"{controller_class.__name__} must declare @Shield.register."
            )

        controller = controller_class(app, route, controllers_path, auth)
        definitions = _extract_tool_definitions(controller_class)
        if not definitions:
            raise ValueError(f"{controller_class.__name__} must declare at least one @Tool.")
        for definition in definitions:
            handler = getattr(controller, definition.handler_name)
            controller.mcp.tool(
                name=definition.name,
                description=definition.description,
            )(_shielded_handler(handler))

        mcp_app = controller.mcp.http_app(path="/")
        mounted.append((route, mcp_app))

    if mounted:
        # Register nested mounts first so a parent mount cannot swallow a child.
        for route, mcp_app in sorted(mounted, key=lambda item: -len(item[0])):
            app.mount(route, mcp_app, name=route.strip("/").replace("/", "_"))
        previous_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(host: FastAPI):
            async with previous_lifespan(host):
                async with AsyncExitStack() as stack:
                    for _, mcp_app in mounted:
                        await stack.enter_async_context(mcp_app.lifespan(host))
                    yield

        app.router.lifespan_context = lifespan

    return app
