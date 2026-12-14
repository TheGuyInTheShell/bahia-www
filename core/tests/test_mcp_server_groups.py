"""Explicit server identities and controller grouping over the real MCP transport."""

import importlib
import json
import time
from types import ModuleType
from unittest.mock import patch

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastmcp.server.auth.providers.jwt import JWTVerifier

from core.lib.decorators.mcp import Tool
from core.lib.register.mcp import MCP, MCPServerConfig
from core.security.shield import Shield

mcp_registry = importlib.import_module("core.lib.register.auto_router_mcp")

KEY = "isolated-mcp-server-groups-signing-key"
SERVERS: dict[str, MCPServerConfig] = {
    "bahia": {"name": "BahiaMCP", "path": "/mcp/"},
    "reporting": {"name": "ReportingMCP", "path": "/mcp/reporting/"},
}


def controller_module(name: str, server: str | None, tool_name: str) -> ModuleType:
    module = ModuleType(f"src.mcp.{name}.controller")

    @Tool(name=tool_name, description="Test grouped tool.")
    @Shield.need(
        name=f"{name}.read", action="read", type="mcp", description="Test grouped tool."
    )
    async def handler(self) -> str:
        return name

    attrs = {
        "__module__": module.__name__,
        "handler": handler,
    }
    if server is not None:
        attrs["mcp_server"] = server
    controller = Shield.register(context="MCP")(type(name, (MCP,), attrs))
    setattr(module, name, controller)
    return module


def register(modules: list[ModuleType], servers=None) -> FastAPI:
    app = FastAPI()
    paths = [
        (module.__name__.removesuffix(".controller").replace(".", "/"), [], ["controller.py"])
        for module in modules
    ]
    by_name = {module.__name__: module for module in modules}
    with (
        patch.object(mcp_registry.os, "walk", return_value=paths),
        patch.object(mcp_registry, "import_module", side_effect=by_name.__getitem__),
    ):
        mcp_registry.auto_router_mcp(
            app,
            "src/mcp",
            servers=SERVERS if servers is None else servers,
            auth=JWTVerifier(public_key=KEY, algorithm="HS256"),
        )
    return app


def result(response):
    assert response.status_code == 200, response.text
    if response.headers["content-type"].startswith("text/event-stream"):
        payload = json.loads(next(
            line[5:] for line in response.text.splitlines() if line.startswith("data:")
        ))
    else:
        payload = response.json()
    assert "error" not in payload, payload
    return payload["result"]


def initialize(client: TestClient, path: str):
    token = jwt.encode({"sub": "test", "exp": int(time.time()) + 60}, KEY, algorithm="HS256")
    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {token}",
    }
    response = client.post(path, headers=headers, json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "group-test", "version": "1"},
        },
    })
    initialized = result(response)
    headers["MCP-Session-Id"] = response.headers["mcp-session-id"]
    headers["MCP-Protocol-Version"] = initialized["protocolVersion"]
    notification = client.post(path, headers=headers, json={
        "jsonrpc": "2.0", "method": "notifications/initialized",
    })
    assert notification.status_code == 202
    return headers, initialized


@pytest.mark.parametrize("reverse", [False, True])
def test_controllers_share_explicit_server_and_nested_server_is_isolated(reverse):
    modules = [
        controller_module("KnowledgeController", "bahia", "search"),
        controller_module("WorkspaceController", "bahia", "messages"),
        controller_module("ReportsController", "reporting", "search"),
    ]
    if reverse:
        modules.reverse()
    app = register(modules)
    with TestClient(app) as client:
        for path, name, expected in (
            ("/mcp/", "BahiaMCP", {"search", "messages"}),
            ("/mcp/reporting/", "ReportingMCP", {"search"}),
        ):
            unauthenticated = client.post(
                path,
                headers={"Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            )
            assert unauthenticated.status_code == 401
            headers, initialized = initialize(client, path)
            assert initialized["serverInfo"]["name"] == name
            listed = result(client.post(path, headers=headers, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/list",
            }))
            assert {tool["name"] for tool in listed["tools"]} == expected
            with patch.object(Shield, "authorize") as authorize:
                called = result(client.post(path, headers=headers, json={
                    "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "search", "arguments": {}},
                }))
            assert not called.get("isError"), called
            authorize.assert_awaited_once()
            expected_controller = (
                "KnowledgeController" if name == "BahiaMCP" else "ReportsController"
            )
            assert expected_controller in called["content"][0]["text"]


@pytest.mark.parametrize("server", [None, "undeclared"])
def test_controller_requires_declared_server(server):
    with pytest.raises(ValueError, match="server"):
        register([controller_module("UnboundController", server, "search")])


def test_duplicate_tools_are_rejected_within_a_server():
    with pytest.raises(ValueError, match="Duplicate MCP tool"):
        register([
            controller_module("FirstController", "bahia", "search"),
            controller_module("SecondController", "bahia", "search"),
        ])


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
def test_duplicate_normalized_endpoints_are_rejected(path):
    with pytest.raises(ValueError, match="Duplicate MCP.*path"):
        register([], {
            "bahia": {"name": "BahiaMCP", "path": "/mcp/"},
            "other": {"name": "OtherMCP", "path": path},
        })


@pytest.mark.parametrize("config", [
    {"name": "", "path": "/mcp/"},
    {"name": " ", "path": "/mcp/"},
    {"name": "BahiaMCP", "path": ""},
    {"name": "BahiaMCP", "path": "mcp"},
    {"name": "BahiaMCP", "path": "/"},
    {"name": "BahiaMCP", "path": "/mcp/?query=1"},
    {"name": "BahiaMCP", "path": "/mcp/../other/"},
])
def test_invalid_server_definition_is_rejected(config):
    with pytest.raises(ValueError, match="MCP"):
        register([], {"bahia": config})


def test_controllers_receive_one_shared_instance_per_declared_server():
    from fastmcp import FastMCP

    modules = [
        controller_module("FirstController", "bahia", "first"),
        controller_module("SecondController", "bahia", "second"),
        controller_module("ReportsController", "reporting", "reports"),
    ]
    with patch.object(mcp_registry, "FastMCP", wraps=FastMCP, create=True) as factory:
        register(modules)
    assert factory.call_count == 2
    assert {call.kwargs["name"] for call in factory.call_args_list} == {
        "BahiaMCP", "ReportingMCP",
    }
