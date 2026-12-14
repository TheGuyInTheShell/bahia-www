import pytest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient

from main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app, client=("127.0.0.1", 50002)) as test_client:
        yield test_client


def test_public_client_auth_routes_are_registered(client):
    paths = set(app.openapi()["paths"])

    assert "/api/v1/auth/device/code" in paths
    assert "/api/v1/auth/device/verify" in paths
    assert "/api/v1/auth/authorize" in paths
    assert "/api/v1/auth/authorize/decision" in paths
    assert "/api/v1/auth/token" in paths
    assert "/api/v1/auth/revoke" in paths
    assert "/api/v1/auth/refresh" in paths
    assert "/api/v1/auth/session" in paths


def test_oauth_token_route_disables_guard_suspicious_detection():
    from core.security.guards import guard

    route_id = "src.api.auth.controller.AuthController.token"
    route_config = guard.get_route_config(route_id)

    assert route_config is not None
    assert route_config.enable_suspicious_detection is False


def test_oauth_authorize_decision_route_disables_guard_suspicious_detection():
    from types import SimpleNamespace

    from core.security.guards import guard
    from core.security.guards.extension import AppSecurityMiddleware
    from guard.adapters import StarletteGuardRequest
    from starlette.requests import Request

    path = "/api/v1/auth/authorize/decision"
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [],
            "query_string": b"",
            "app": app,
            "route": SimpleNamespace(endpoint=lambda: None),
        }
    )
    guard_request = StarletteGuardRequest(request)
    middleware = object.__new__(AppSecurityMiddleware)
    middleware._populate_guard_state(guard_request, request)
    route_id = guard_request.state.guard_route_id
    route_config = guard.get_route_config(route_id)

    assert route_id == "src.api.auth.controller.AuthController.decide_oauth_authorization"
    assert route_config is not None
    assert route_config.enable_suspicious_detection is False


def test_oauth_discovery_publishes_opencode_cimd_and_pkce(client):
    from core.config.settings import settings

    authorization = client.get("/.well-known/oauth-authorization-server")
    resource = client.get("/.well-known/oauth-protected-resource/mcp")

    assert authorization.status_code == 200
    assert authorization.json()["client_id_metadata_document_supported"] is True
    assert authorization.json()["revocation_endpoint"].endswith(
        "/api/v1/auth/revoke"
    )
    assert authorization.json()["code_challenge_methods_supported"] == ["S256"]
    assert authorization.json()["resource_parameter_supported"] is True
    assert authorization.json()["token_endpoint_auth_methods_supported"] == [
        "none",
        "client_secret_post",
        "client_secret_basic",
    ]
    assert resource.status_code == 200
    assert resource.json()["scopes_supported"] == ["knowledge.documents.read"]
    assert resource.json()["resource"] == f"{settings.URL.rstrip('/')}/mcp/"


def test_authorize_accepts_chatgpt_cimd_client_with_declared_redirect(client):
    from src.api.auth.helpers import OAuthClient
    from core.config.settings import settings

    client_id = "https://chatgpt.com/oauth/test/client.json"
    redirect_uri = "https://chatgpt.com/connector/oauth/test"
    state = "state-" + "s" * 1033
    oauth_client = OAuthClient(
        client_id=client_id,
        redirect_uris=(redirect_uri,),
        token_endpoint_auth_method="none",
        client_secret=None,
        is_mcp=True,
    )
    with patch(
        "src.api.auth.controller.resolve_oauth_client",
        new_callable=AsyncMock,
        side_effect=[oauth_client, oauth_client],
    ), patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        side_effect=[23, 23],
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.create_authorization_code",
        new_callable=AsyncMock,
        return_value="opaque-code",
    ):
        consent = client.get(
            "/api/v1/auth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "scope": "knowledge.documents.read",
                "resource": f"{settings.URL.rstrip('/')}/mcp/",
            },
        )
        assert consent.status_code == 200
        import re

        csrf_match = re.search(
            r'name="csrf_token" value="([^"]+)"', consent.text
        )
        assert csrf_match is not None
        csrf_token = csrf_match.group(1)
        response = client.post(
            "/api/v1/auth/authorize/decision",
            data={
                "csrf_token": csrf_token,
                "decision": "approve",
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "scope": "knowledge.documents.read",
                "resource": f"{settings.URL.rstrip('/')}/mcp/",
            },
            follow_redirects=False,
        )

    assert consent.status_code == 200
    assert "Autorizar acceso a Knowledge" in consent.text
    assert response.status_code == 302
    from urllib.parse import parse_qs, urlsplit

    assert response.headers["location"].startswith(f"{redirect_uri}?")
    assert parse_qs(urlsplit(response.headers["location"]).query) == {
        "code": ["opaque-code"],
        "state": [state],
    }


def test_confidential_mcp_client_requires_secret_at_token_exchange(client):
    from src.api.auth.helpers import OAuthClient
    from src.api.auth.types import TokenResponse
    from core.config.settings import settings

    client_id = "gemini-mcp-client"
    oauth_client = OAuthClient(
        client_id=client_id,
        redirect_uris=("https://gemini.example/callback",),
        token_endpoint_auth_method="client_secret_post",
        client_secret="test-secret",
        is_mcp=True,
    )
    user = type("User", (), {"id": 23})()
    with patch(
        "src.api.auth.helpers.resolve_oauth_client",
        new_callable=AsyncMock,
        return_value=oauth_client,
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.consume_authorization_code",
        new_callable=AsyncMock,
        return_value=23,
    ), patch(
        "src.modules.auth.services.AuthService.get_user_by_id",
        new_callable=AsyncMock,
        return_value=(user, None),
    ), patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.issue_tokens",
        new_callable=AsyncMock,
        return_value=TokenResponse(
            access_token="access.jwt",
            expires_in=3600,
            refresh_token="refresh.jwt",
        ),
    ) as issue_tokens:
        rejected = client.post(
            "/api/v1/auth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": "wrong-secret",
                "redirect_uri": "https://gemini.example/callback",
                "code": "single-use-code",
                "code_verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
                "resource": f"{settings.URL.rstrip('/')}/mcp/",
            },
        )
        accepted = client.post(
            "/api/v1/auth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": "test-secret",
                "redirect_uri": "https://gemini.example/callback",
                "code": "single-use-code",
                "code_verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
            },
        )

    assert rejected.status_code == 401
    assert rejected.json() == {"error": "invalid_client"}
    assert accepted.status_code == 200
    assert accepted.json() == {
        "access_token": "access.jwt",
        "token_type": "bearer",
        "expires_in": 3600,
        "refresh_token": "refresh.jwt",
        "scope": "knowledge.documents.read",
    }
    issue_tokens.assert_awaited_once()


def test_cimd_metadata_fetch_rejects_untrusted_hosts():
    from src.api.auth.helpers import fetch_cimd_metadata

    import asyncio

    assert asyncio.run(fetch_cimd_metadata("https://attacker.invalid/client.json")) is None


def test_cimd_metadata_fetch_validates_client_identity_and_redirect(monkeypatch):
    import asyncio
    import json

    from src.api.auth.helpers import fetch_cimd_metadata

    client_id = "https://chatgpt.com/oauth/test/client.json"
    metadata = {
        "client_id": client_id,
        "redirect_uris": ["https://chatgpt.com/connector/oauth/test"],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }

    class MockResponse:
        status_code = 200
        headers = {"content-length": str(len(json.dumps(metadata)))}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def aiter_bytes(self):
            yield json.dumps(metadata).encode()

    class MockClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        def stream(self, *_args, **_kwargs):
            return MockResponse()

    monkeypatch.setattr(
        "src.api.auth.helpers.httpx.AsyncClient",
        lambda **_kwargs: MockClient(),
    )

    assert asyncio.run(fetch_cimd_metadata(client_id)) == metadata


def test_confidential_oauth_client_is_loaded_from_backend_configuration(monkeypatch):
    import asyncio

    from pydantic import SecretStr

    from core.config.settings import OAuthConfidentialClient, settings
    from src.api.auth.helpers import resolve_oauth_client

    client_id = "gemini-client-id"
    monkeypatch.setattr(
        settings,
        "AUTH_OAUTH_CONFIDENTIAL_CLIENTS",
        {
            client_id: OAuthConfidentialClient(
                client_secret=SecretStr("s" * 32),
                redirect_uris=["https://gemini.example/callback"],
                token_endpoint_auth_method="client_secret_basic",
            )
        },
    )

    oauth_client = asyncio.run(resolve_oauth_client(client_id))

    assert oauth_client is not None
    assert oauth_client.is_mcp is True
    assert oauth_client.token_endpoint_auth_method == "client_secret_basic"
    assert oauth_client.redirect_uris == ("https://gemini.example/callback",)


def test_database_oauth_client_profile_is_resolved_for_mcp(monkeypatch):
    import asyncio

    from src.api.auth.helpers import resolve_oauth_client
    from src.modules.auth.confidential_clients.schemas import OAuthClientCredentials
    from src.modules.auth.confidential_clients.services import (
        ConfidentialOAuthClientService,
    )

    profile = OAuthClientCredentials(
        client_id="bahia-gemini-generated-profile",
        redirect_uris=["https://gemini.example/callback"],
        token_endpoint_auth_method="client_secret_post",
        client_secret="a-profile-secret",
    )
    monkeypatch.setattr(
        ConfidentialOAuthClientService,
        "get_credentials",
        AsyncMock(return_value=(profile, None)),
    )

    oauth_client = asyncio.run(resolve_oauth_client(profile.client_id))

    assert oauth_client is not None
    assert oauth_client.is_mcp is True
    assert oauth_client.client_secret == "a-profile-secret"
    assert oauth_client.redirect_uris == ("https://gemini.example/callback",)


def test_confidential_oauth_client_supports_client_secret_basic(monkeypatch):
    import asyncio
    import base64

    from fastapi import Request
    from src.api.auth.helpers import OAuthClient, authenticate_oauth_client

    secret = "test-secret"
    credentials = base64.b64encode(
        f"gemini-client-id:{secret}".encode()
    ).decode()
    request = Request(
        {
            "type": "http",
            "headers": [(b"authorization", f"Basic {credentials}".encode())],
        }
    )
    oauth_client = OAuthClient(
        client_id="gemini-client-id",
        redirect_uris=("https://gemini.example/callback",),
        token_endpoint_auth_method="client_secret_basic",
        client_secret=secret,
        is_mcp=True,
    )
    assert secret not in repr(oauth_client)
    with patch(
        "src.api.auth.helpers.resolve_oauth_client",
        new_callable=AsyncMock,
        return_value=oauth_client,
    ):
        authenticated = asyncio.run(
            authenticate_oauth_client(request, None, None)
        )

    assert authenticated == oauth_client


def test_oauth_revocation_accepts_standard_token_parameter(client):
    from src.api.auth.helpers import OAuthClient

    with patch(
        "src.api.auth.controller.authenticate_oauth_client",
        new_callable=AsyncMock,
        return_value=OAuthClient(
            client_id="https://chatgpt.com/oauth/test/client.json",
            redirect_uris=(),
            token_endpoint_auth_method="none",
            client_secret=None,
            is_mcp=True,
        ),
    ), patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.revoke",
        new_callable=AsyncMock,
        return_value=False,
    ) as revoke:
        response = client.post(
            "/api/v1/auth/revoke",
            data={
                "token": "an-unknown-token",
                "client_id": "https://chatgpt.com/oauth/test/client.json",
            },
        )

    assert response.status_code == 200
    assert response.json() == {}
    revoke.assert_awaited_once_with(
        "an-unknown-token",
        "https://chatgpt.com/oauth/test/client.json",
    )


def test_authorize_rejects_wrong_mcp_resource(client):
    from src.api.auth.helpers import OAuthClient

    client_id = "https://chatgpt.com/oauth/test/client.json"
    with patch(
        "src.api.auth.controller.resolve_oauth_client",
        new_callable=AsyncMock,
        return_value=OAuthClient(
            client_id=client_id,
            redirect_uris=("https://chatgpt.com/connector/oauth/test",),
            token_endpoint_auth_method="none",
            client_secret=None,
            is_mcp=True,
        ),
    ):
        response = client.get(
            "/api/v1/auth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": "https://chatgpt.com/connector/oauth/test",
                "state": "state-value-long-enough",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "resource": "https://attacker.invalid/",
            },
        )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_target"}


def test_authorize_rejects_noncanonical_mcp_resource(client):
    from src.api.auth.helpers import OAuthClient
    from core.config.settings import settings

    client_id = "https://chatgpt.com/oauth/test/client.json"
    with patch(
        "src.api.auth.controller.resolve_oauth_client",
        new_callable=AsyncMock,
        return_value=OAuthClient(
            client_id=client_id,
            redirect_uris=("https://chatgpt.com/connector/oauth/test",),
            token_endpoint_auth_method="none",
            client_secret=None,
            is_mcp=True,
        ),
    ):
        response = client.get(
            "/api/v1/auth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": "https://chatgpt.com/connector/oauth/test",
                "state": "state-value-long-enough",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "resource": f"{settings.URL.rstrip('/')}/",
            },
        )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_target"}


def test_generic_mcp_endpoint_advertises_oauth_metadata(client):
    response = client.post("/mcp/", json={})

    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert "resource_metadata=" in challenge
    assert "/.well-known/oauth-protected-resource/mcp" in challenge
    assert 'scope="knowledge.documents.read"' in challenge

    from core.config.settings import settings

    metadata = client.get("/.well-known/oauth-protected-resource/mcp")
    assert metadata.status_code == 200
    assert metadata.json()["resource"] == f"{settings.URL.rstrip('/')}/mcp/"


def test_protected_api_rejects_an_access_token_whose_session_ended(client):
    from src.modules.auth.services import AuthService

    token, error = AuthService().create_token(
        data={"sub": "alice", "id": 23, "role": "1", "sid": "revoked-session"}
    )
    assert error is None and token is not None

    with patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.is_active",
        new_callable=AsyncMock,
        return_value=False,
    ):
        response = client.get(
            "/api/v1/extension/manifests",
            params={
                "client": "gemini-web",
                "domain": "gemini.google.com",
                "extension_version": "1.0.0",
            },
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 401


def test_web_refresh_rotates_through_the_server_side_session(client):
    from src.api.auth.types import TokenResponse

    with patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.rotate_tokens",
        new_callable=AsyncMock,
        return_value=TokenResponse(
            access_token="new-access.jwt",
            expires_in=3600,
            refresh_token="new-refresh.jwt",
        ),
    ) as rotate:
        client.cookies.set("refresh_token", "web-refresh.jwt", path="/")
        try:
            response = client.post("/api/v1/auth/refresh")
        finally:
            client.cookies.delete("refresh_token")

    assert response.status_code == 200
    rotate.assert_awaited_once_with("web-refresh.jwt", "bahia-web")
    assert client.cookies.get("access_token") == "new-access.jwt"


def test_web_refresh_rejects_a_session_that_is_no_longer_active(client):
    with patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.rotate_tokens",
        new_callable=AsyncMock,
        return_value=None,
    ):
        client.cookies.set("refresh_token", "replayed.jwt", path="/")
        try:
            response = client.post("/api/v1/auth/refresh")
        finally:
            client.cookies.delete("refresh_token")

    assert response.status_code == 401
    assert client.cookies.get("access_token") is None


def test_web_sign_out_revokes_the_server_side_session(client):
    with patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.revoke",
        new_callable=AsyncMock,
        return_value=True,
    ) as revoke:
        client.cookies.set("refresh_token", "web-refresh.jwt", path="/")
        try:
            response = client.get("/partials/sign/out", follow_redirects=False)
        finally:
            client.cookies.delete("refresh_token")

    assert response.status_code == 303
    revoke.assert_awaited_once_with("web-refresh.jwt", "bahia-web")


def test_web_sign_out_revokes_from_the_access_token_when_refresh_is_gone(client):
    from src.modules.auth.services import AuthService

    token, error = AuthService().create_token(
        data={
            "sub": "alice",
            "id": 23,
            "role": "1",
            "sid": "web-session",
            "client_id": "bahia-web",
        }
    )
    assert error is None and token is not None
    with patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.revoke_session",
        new_callable=AsyncMock,
        return_value=True,
    ) as revoke_session:
        client.cookies.set("access_token", token, path="/")
        try:
            response = client.get("/partials/sign/out", follow_redirects=False)
        finally:
            client.cookies.delete("access_token")

    assert response.status_code == 303
    revoke_session.assert_awaited_once_with("web-session")


def test_extension_cors_does_not_trust_every_chrome_extension(client):
    from fastapi.middleware.cors import CORSMiddleware

    from main import app

    cors_middlewares = [
        middleware
        for middleware in app.user_middleware
        if middleware.cls is CORSMiddleware
    ]

    assert all(middleware.kwargs.get("allow_origins") != ["*"] for middleware in cors_middlewares)
    extension_cors = next(
        middleware
        for middleware in cors_middlewares
        if "allow_origin_regex" in middleware.kwargs
    )
    allow_origin_regex = extension_cors.kwargs["allow_origin_regex"]
    assert isinstance(allow_origin_regex, str)
    assert "chrome-extension" not in allow_origin_regex


def test_device_code_rejects_unregistered_client(client):
    response = client.post(
        "/api/v1/auth/device/code", json={"client_id": "unknown-client"}
    )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_client"}


def test_device_code_returns_rfc8628_response(client):
    from src.modules.auth.client_grants.schemas import DeviceGrantResponse

    response_data = DeviceGrantResponse(
        device_code="d" * 43,
        user_code="ABCD2345",
        verification_uri="https://api.example.test/api/v1/auth/device/verify",
        verification_uri_complete="https://api.example.test/api/v1/auth/device/verify?user_code=ABCD2345",
        expires_in=600,
        interval=5,
    )
    with patch(
        "src.modules.auth.client_grants.services.ClientGrantService.create_device_authorization",
        new_callable=AsyncMock,
        return_value=response_data,
    ):
        response = client.post(
            "/api/v1/auth/device/code", json={"client_id": "bahia-cli"}
        )

    assert response.status_code == 200
    assert response.json()["user_code"] == "ABCD2345"
    assert response.json()["expires_in"] == 600


def test_token_rejects_unsupported_grant(client):
    response = client.post(
        "/api/v1/auth/token",
        data={"grant_type": "password", "client_id": "bahia-extension"},
    )

    assert response.status_code == 400
    assert response.json() == {"error": "unsupported_grant_type"}


def test_pkce_token_exchange_returns_common_bearer_session(client, monkeypatch):
    from src.api.auth.types import TokenResponse
    from core.config.settings import settings

    monkeypatch.setattr(settings, "AUTH_EXTENSION_REDIRECT_URIS", "https://ext.chromiumapp.org/")
    user = type("User", (), {"id": 23})()
    with patch(
        "src.modules.auth.client_grants.services.ClientGrantService.consume_authorization_code",
        new_callable=AsyncMock,
        return_value=23,
    ), patch(
        "src.modules.auth.services.AuthService.get_user_by_id",
        new_callable=AsyncMock,
        return_value=(user, None),
    ), patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.issue_tokens",
        new_callable=AsyncMock,
        return_value=TokenResponse(
            access_token="access.jwt",
            expires_in=3600,
            refresh_token="refresh.jwt",
        ),
    ):
        response = client.post(
            "/api/v1/auth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "bahia-extension",
                "redirect_uri": "https://ext.chromiumapp.org/",
                "code": "single-use-code",
                "code_verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
            },
        )

    assert response.status_code == 200
    assert response.json() == {
        "access_token": "access.jwt",
        "token_type": "bearer",
        "expires_in": 3600,
        "refresh_token": "refresh.jwt",
        "scope": "",
    }


def test_authorize_requires_exact_registered_redirect_and_preserves_state(client, monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "AUTH_EXTENSION_REDIRECT_URIS", "https://ext.chromiumapp.org/")
    with patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        return_value=23,
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.create_authorization_code",
        new_callable=AsyncMock,
        return_value="opaque-code",
    ):
        response = client.get(
            "/api/v1/auth/authorize",
            params={
                "response_type": "code",
                "client_id": "bahia-extension",
                "redirect_uri": "https://ext.chromiumapp.org/",
                "state": "state-value-long-enough",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    assert response.headers["location"] == (
        "https://ext.chromiumapp.org/?code=opaque-code&state=state-value-long-enough"
    )


def test_authorize_rejects_unregistered_redirect(client, monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "AUTH_EXTENSION_REDIRECT_URIS", "https://ext.chromiumapp.org/")
    response = client.get(
        "/api/v1/auth/authorize",
        params={
            "response_type": "code",
            "client_id": "bahia-extension",
            "redirect_uri": "https://attacker.invalid/callback",
            "state": "state-value-long-enough",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
        },
    )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_redirect_uri"}


def test_authorize_accepts_opencode_loopback_callback_with_dynamic_port(client):
    from core.config.settings import settings

    with patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        side_effect=[23, 23],
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.create_authorization_code",
        new_callable=AsyncMock,
        return_value="opaque-code",
    ):
        consent = client.get(
            "/api/v1/auth/authorize",
            params={
                "response_type": "code",
                "client_id": settings.AUTH_MCP_CLIENT_ID,
                "redirect_uri": "http://127.0.0.1:52817/callback",
                "state": "state-value-long-enough",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
            },
        )
        import re

        csrf_match = re.search(
            r'name="csrf_token" value="([^"]+)"', consent.text
        )
        assert csrf_match is not None
        csrf_token = csrf_match.group(1)
        response = client.post(
            "/api/v1/auth/authorize/decision",
            data={
                "csrf_token": csrf_token,
                "decision": "approve",
                "response_type": "code",
                "client_id": settings.AUTH_MCP_CLIENT_ID,
                "redirect_uri": "http://127.0.0.1:52817/callback",
                "state": "state-value-long-enough",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "scope": "knowledge.documents.read",
            },
            follow_redirects=False,
        )

    assert consent.status_code == 200
    assert response.status_code == 302
    assert response.headers["location"].startswith(
        "http://127.0.0.1:52817/callback?code=opaque-code&state="
    )


@pytest.mark.parametrize(
    "redirect_uri",
    [
        "http://127.0.0.1:52817/other",
        "http://127.0.0.1/callback",
        "http://127.0.0.1:notaport/callback",
        "http://localhost:52817/callback?next=https://attacker.invalid",
        "http://attacker.invalid:52817/callback",
        "https://127.0.0.1:52817/callback",
    ],
)
def test_opencode_redirect_rejects_non_loopback_or_unregistered_uri(
    client, redirect_uri
):
    from core.config.settings import settings

    response = client.get(
        "/api/v1/auth/authorize",
        params={
            "response_type": "code",
            "client_id": settings.AUTH_MCP_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "state": "state-value-long-enough",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
        },
    )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_redirect_uri"}


def test_authorize_continues_through_web_sign_in_when_cookie_is_missing(client, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from core.config.settings import settings

    monkeypatch.setattr(settings, "AUTH_EXTENSION_REDIRECT_URIS", "https://ext.chromiumapp.org/")
    with patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        return_value=None,
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.create_authorization_code",
        new_callable=AsyncMock,
    ) as create_code:
        response = client.get(
            "/api/v1/auth/authorize",
            params={
                "response_type": "code",
                "client_id": "bahia-extension",
                "redirect_uri": "https://ext.chromiumapp.org/",
                "state": "state-value-long-enough",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )

    assert response.status_code == 302
    location = urlsplit(response.headers["location"])
    assert location.path == "/sign/in"
    continuation = parse_qs(location.query)["next"][0]
    assert continuation.startswith("/api/v1/auth/authorize?")
    assert "redirect_uri=https%3A%2F%2Fext.chromiumapp.org%2F" in continuation
    create_code.assert_not_awaited()


def test_web_sign_in_continuation_accepts_only_local_paths():
    from src.app.partials.sign.continuation import safe_local_continuation

    assert safe_local_continuation("/api/v1/auth/authorize?state=abc") == (
        "/api/v1/auth/authorize?state=abc"
    )
    assert safe_local_continuation("https://attacker.invalid/") == "/dashboard"
    assert safe_local_continuation("//attacker.invalid/") == "/dashboard"
    assert safe_local_continuation("\\\\attacker.invalid") == "/dashboard"


@pytest.fixture
def oauth_browser(monkeypatch):
    from main import app_templates
    from src.domain.services.system_personalization import DEFAULT_PERSONALIZATION

    # Exercise HTTP middleware without starting database or background services.
    monkeypatch.setattr(
        app_templates,
        "context_processors",
        [
            *app_templates.context_processors,
            lambda request: {"personalization": DEFAULT_PERSONALIZATION},
        ],
    )
    return TestClient(app, client=("203.0.113.71", 50071))


def test_mcp_authorize_reaches_sign_in_with_oauth_continuation(oauth_browser):
    from html import unescape
    from urllib.parse import parse_qs, urlencode, urlsplit

    from core.config.settings import settings
    from src.api.auth.helpers import OAuthClient

    oauth_client = OAuthClient(
        client_id="bahia-gemini-test",
        redirect_uris=("https://oauth-redirect.googleusercontent.com/r/test",),
        token_endpoint_auth_method="client_secret_post",
        client_secret=None,
        is_mcp=True,
    )
    with patch(
        "src.api.auth.controller.resolve_oauth_client",
        new_callable=AsyncMock,
        return_value=oauth_client,
    ), patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        return_value=None,
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.create_authorization_code",
        new_callable=AsyncMock,
    ) as create_code:
        query = urlencode(
            {
                "response_type": "code",
                "client_id": oauth_client.client_id,
                "redirect_uri": oauth_client.redirect_uris[0],
                "state": "test-state-" + "a" * 700,
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "scope": "knowledge.documents.read",
                "resource": f"{settings.URL.rstrip('/')}/mcp/",
            },
            safe=":/",
        )
        response = oauth_browser.get(f"/api/v1/auth/authorize?{query}")

    assert response.status_code == 200
    assert response.url.path == "/sign/in"
    continuation = parse_qs(urlsplit(str(response.url)).query)["next"][0]
    assert continuation in unescape(response.text)
    assert 'hx-post="/partials/sign/in"' in response.text
    create_code.assert_not_awaited()


def test_sign_in_post_preserves_valid_oauth_continuation(oauth_browser):
    from types import SimpleNamespace
    from urllib.parse import urlencode

    from src.api.auth.types import TokenResponse

    assert oauth_browser.get("/sign/in").status_code == 200
    continuation = "/api/v1/auth/authorize?" + urlencode(
        {
            "redirect_uri": "https://oauth-redirect.googleusercontent.com/r/test",
            "resource": "https://example.test/mcp/",
            "state": "test-state-" + "a" * 700,
        }
    )
    with patch(
        "src.modules.auth.services.AuthService.authenticate_user",
        new_callable=AsyncMock,
        return_value=(SimpleNamespace(id=23), None),
    ), patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.issue_tokens",
        new_callable=AsyncMock,
        return_value=TokenResponse(
            access_token="test-access.jwt",
            expires_in=3600,
            refresh_token="test-refresh.jwt",
        ),
    ):
        response = oauth_browser.post(
            "/partials/sign/in",
            data={
                "username": "test-user",
                "password": "test-password",
                "csrf_token": oauth_browser.cookies["csrf_token"],
                "next": continuation,
            },
            follow_redirects=False,
        )

    assert response.status_code == 200
    assert response.headers["hx-redirect"] == continuation


@pytest.mark.parametrize(
    "continuation",
    ["https://attacker.invalid/", "//attacker.invalid/", "\\\\attacker.invalid"],
)
def test_sign_in_does_not_render_external_continuations(oauth_browser, continuation):
    response = oauth_browser.get("/sign/in", params={"next": continuation})

    assert response.status_code == 200
    assert 'name="next" value="/dashboard"' in response.text
    assert continuation not in response.text


def test_sign_in_post_still_requires_csrf(oauth_browser):
    assert oauth_browser.get("/sign/in").status_code == 200
    with patch(
        "src.modules.auth.services.AuthService.authenticate_user",
        new_callable=AsyncMock,
    ) as authenticate:
        response = oauth_browser.post(
            "/partials/sign/in",
            data={"username": "test-user", "password": "test-password"},
        )

    assert response.status_code == 403
    authenticate.assert_not_awaited()


def test_device_approval_post_requires_csrf_token(client):
    response = client.post(
        "/api/v1/auth/device/verify",
        data={"user_code": "ABCD2345", "decision": "approve"},
    )

    assert response.status_code == 403


def test_device_verification_requires_login_then_preserves_user_code(client):
    from urllib.parse import parse_qs, urlsplit

    with patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        return_value=None,
    ):
        response = client.get(
            "/api/v1/auth/device/verify?user_code=ABCD2345",
            follow_redirects=False,
        )

    assert response.status_code == 302
    location = urlsplit(response.headers["location"])
    assert location.path == "/sign/in"
    continuation = parse_qs(location.query)["next"][0]
    assert continuation == "/api/v1/auth/device/verify?user_code=ABCD2345"


def test_device_approval_requires_csrf_and_binds_the_current_user(client):
    csrf_token = client.cookies.get("csrf_token")
    with patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        return_value=23,
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.approve_device",
        new_callable=AsyncMock,
        return_value=True,
    ) as approve:
        response = client.post(
            "/api/v1/auth/device/verify",
            data={
                "csrf_token": csrf_token,
                "user_code": "ABCD2345",
                "decision": "approve",
            },
        )

    assert response.status_code == 200
    assert response.json() == {"status": "approved"}
    approve.assert_awaited_once_with("ABCD2345", 23)


def test_device_authorization_browser_approval_and_token_exchange(client):
    from src.api.auth.types import TokenResponse
    from src.modules.auth.client_grants.schemas import DeviceGrantResponse

    issued = DeviceGrantResponse(
        device_code="opaque-device-code",
        user_code="ABCD2345",
        verification_uri="https://api.example.test/api/v1/auth/device/verify",
        verification_uri_complete="https://api.example.test/api/v1/auth/device/verify?user_code=ABCD2345",
        expires_in=600,
        interval=5,
    )
    with patch(
        "src.modules.auth.client_grants.services.ClientGrantService.create_device_authorization",
        new_callable=AsyncMock,
        return_value=issued,
    ):
        created = client.post(
            "/api/v1/auth/device/code", json={"client_id": "bahia-cli"}
        )
    assert created.status_code == 200

    csrf_token = client.cookies.get("csrf_token")
    with patch(
        "src.api.auth.controller.AuthController._current_user_id",
        new_callable=AsyncMock,
        return_value=23,
    ), patch(
        "src.modules.auth.client_grants.services.ClientGrantService.approve_device",
        new_callable=AsyncMock,
        return_value=True,
    ):
        approved = client.post(
            "/api/v1/auth/device/verify",
            data={
                "csrf_token": csrf_token,
                "user_code": created.json()["user_code"],
                "decision": "approve",
            },
        )
    assert approved.json() == {"status": "approved"}

    user = type("User", (), {"id": 23})()
    with patch(
        "src.modules.auth.client_grants.services.ClientGrantService.poll_device_code",
        new_callable=AsyncMock,
        return_value=("approved", 23),
    ), patch(
        "src.modules.auth.services.AuthService.get_user_by_id",
        new_callable=AsyncMock,
        return_value=(user, None),
    ), patch(
        "src.modules.auth.client_sessions.services.ClientSessionService.issue_tokens",
        new_callable=AsyncMock,
        return_value=TokenResponse(
            access_token="api-access.jwt",
            expires_in=3600,
            refresh_token="api-refresh.jwt",
        ),
    ):
        tokens = client.post(
            "/api/v1/auth/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": "bahia-cli",
                "device_code": created.json()["device_code"],
            },
        )

    assert tokens.status_code == 200
    assert tokens.json()["access_token"] == "api-access.jwt"
    assert tokens.json()["refresh_token"] == "api-refresh.jwt"
