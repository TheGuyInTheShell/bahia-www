from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import FastAPI, HTTPException
from starlette.requests import Request

from core.config.settings import settings
from core.lib.base.cache_provider import NoOpCacheProvider
from src.modules.auth.shields import AuthShieldApi, AuthShieldMCP


def make_request(app: FastAPI) -> Request:
    return Request(
        {
            "type": "http",
            "app": app,
            "headers": [(b"authorization", b"Bearer test-token")],
            "method": "GET",
            "path": "/protected",
            "query_string": b"",
            "server": ("test", 80),
            "client": ("test", 1),
            "scheme": "http",
        }
    )


def make_resolver(
    has_permission: bool,
    session_active: bool = True,
    resolver_class: type[AuthShieldApi] = AuthShieldApi,
    client_id: str | None = None,
    scope: str | None = None,
) -> AuthShieldApi:
    resolver = object.__new__(resolver_class)
    resolver.AuthService = SimpleNamespace(
        decode_token=lambda token: (
            SimpleNamespace(
                type="access",
                id="11",
                role="7",
                sid="session-abc",
                client_id=client_id,
                scope=scope,
            ),
            None,
        )
    )
    async def get_user_by_id(user_id):
        return SimpleNamespace(id=user_id, role=7), None

    resolver.AuthService.get_user_by_id = get_user_by_id

    class Sessions:
        async def is_active(self, sid):
            return session_active and sid == "session-abc"

    resolver.ClientSessionService = Sessions()

    class Permissions:
        def __init__(self):
            self.get_calls = []
            self.check_calls = []

        async def get_permission(self, name, context, action, type_str):
            self.get_calls.append((name, context, action, type_str))
            return SimpleNamespace(id=23)

        async def check_role_has_permission(self, role, permission_id):
            self.check_calls.append((role, permission_id))
            return has_permission

    resolver.PermissionsService = Permissions()
    return resolver


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["PRODUCTION", "DEVELOPMENT"])
@pytest.mark.parametrize(
    "client_id_kind", ["opencode", "device", "chatgpt", "confidential"]
)
async def test_mcp_token_cannot_authorize_api_permissions(
    monkeypatch, mode, client_id_kind
):
    monkeypatch.setattr(settings, "MODE", mode)
    if client_id_kind == "confidential":
        from pydantic import SecretStr

        from core.config.settings import OAuthConfidentialClient

        monkeypatch.setattr(
            settings,
            "AUTH_OAUTH_CONFIDENTIAL_CLIENTS",
            {
                "gemini-mcp-client": OAuthConfidentialClient(
                    client_secret=SecretStr("s" * 32),
                    redirect_uris=["https://gemini.example/callback"],
                )
            },
        )
    resolver = make_resolver(
        has_permission=True,
        client_id={
            "opencode": settings.AUTH_MCP_CLIENT_ID,
            "device": "bahia-mcp",
            "chatgpt": "https://chatgpt.com/oauth/test/client.json",
            "confidential": "gemini-mcp-client",
        }[client_id_kind],
    )

    with pytest.raises(HTTPException) as exc_info:
        await resolver.resolve(
            name="reports:read",
            type_str="endpoint",
            action="read",
            context="API",
            scopes=None,
            request=make_request(FastAPI()),
        )

    assert exc_info.value.status_code == 403
    permissions = cast(Any, resolver.PermissionsService)
    assert permissions.get_calls == []


@pytest.mark.asyncio
async def test_mcp_tools_do_not_require_role_permissions_or_token_scopes(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "PRODUCTION")
    resolver = make_resolver(
        has_permission=False,
        resolver_class=AuthShieldMCP,
        client_id=settings.AUTH_MCP_CLIENT_ID,
        scope="knowledge.documents.read",
    )

    request = make_request(FastAPI())
    result = await resolver.resolve(
        name="workspace.documents.write",
        type_str="mcp",
        action="write",
        context="MCP",
        scopes=None,
        request=request,
    )

    assert result is True
    assert request.state.mcp_role_id == 7
    permissions = cast(Any, resolver.PermissionsService)
    assert permissions.get_calls == []
    assert permissions.check_calls == []


@pytest.mark.asyncio
async def test_mcp_area_catalog_tool_is_available_without_area_grants(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "PRODUCTION")
    resolver = make_resolver(
        has_permission=True,
        resolver_class=AuthShieldMCP,
        client_id=settings.AUTH_MCP_CLIENT_ID,
        scope="knowledge.documents.read",
    )

    request = make_request(FastAPI())
    result = await resolver.resolve(
        name="knowledge.areas.read",
        type_str="mcp",
        action="read",
        context="MCP",
        scopes=None,
        request=request,
    )

    assert result is True
    assert request.state.mcp_role_id == 7
    permissions = cast(Any, resolver.PermissionsService)
    assert permissions.get_calls == []
    assert permissions.check_calls == []


@pytest.mark.asyncio
async def test_auth_shield_checks_permission_when_cache_is_missing(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "PRODUCTION")
    app = FastAPI()
    resolver = make_resolver(has_permission=True)

    result = await resolver.resolve(
        name="reports:read",
        type_str="endpoint",
        action="read",
        context="API",
        scopes=None,
        request=make_request(app),
    )

    assert result is True
    assert isinstance(app.state.CACHE, NoOpCacheProvider)
    permissions = cast(Any, resolver.PermissionsService)
    assert permissions.get_calls == [
        ("reports:read", "API", "read", "endpoint")
    ]
    assert permissions.check_calls == [(7, 23)]


@pytest.mark.asyncio
async def test_auth_shield_still_denies_when_permission_service_denies(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "PRODUCTION")
    app = FastAPI()
    resolver = make_resolver(has_permission=False)

    with pytest.raises(HTTPException) as exc_info:
        await resolver.resolve(
            name="reports:read",
            type_str="endpoint",
            action="read",
            context="API",
            scopes=None,
            request=make_request(app),
        )

    assert exc_info.value.status_code == 403
    permissions = cast(Any, resolver.PermissionsService)
    assert permissions.check_calls == [(7, 23)]


@pytest.mark.asyncio
async def test_auth_shield_denies_a_revoked_or_legacy_session(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "PRODUCTION")
    app = FastAPI()
    resolver = make_resolver(has_permission=True, session_active=False)

    with pytest.raises(HTTPException) as exc_info:
        await resolver.resolve(
            name="reports:read",
            type_str="endpoint",
            action="read",
            context="API",
            scopes=None,
            request=make_request(app),
        )

    assert exc_info.value.status_code == 401
    permissions = cast(Any, resolver.PermissionsService)
    assert permissions.check_calls == []


@pytest.mark.asyncio
async def test_mcp_shield_requires_a_request_even_in_development(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "DEVELOPMENT")
    resolver = object.__new__(AuthShieldMCP)

    with pytest.raises(HTTPException) as exc_info:
        await resolver.resolve(
            name="knowledge.documents.read",
            type_str="mcp",
            action="read",
            context="MCP",
            scopes=None,
            request=None,
        )

    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_mcp_shield_ignores_role_permissions_in_development(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "DEVELOPMENT")
    app = FastAPI()
    resolver = make_resolver(False, resolver_class=AuthShieldMCP)

    request = make_request(app)
    result = await resolver.resolve(
        name="knowledge.documents.read",
        type_str="mcp",
        action="read",
        context="MCP",
        scopes=None,
        request=request,
    )

    assert result is True
    assert request.state.mcp_role_id == 7


@pytest.mark.asyncio
async def test_api_shield_keeps_existing_development_bypass(monkeypatch):
    monkeypatch.setattr(settings, "MODE", "DEVELOPMENT")
    resolver = object.__new__(AuthShieldApi)

    assert (
        await resolver.resolve(
            name="reports:read",
            type_str="endpoint",
            action="read",
            context="API",
            scopes=None,
            request=None,
        )
        is True
    )
