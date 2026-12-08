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
    assert "/api/v1/auth/token" in paths
    assert "/api/v1/auth/revoke" in paths
    assert "/api/v1/auth/refresh" in paths
    assert "/api/v1/auth/session" in paths


def test_oauth_discovery_publishes_opencode_cimd_and_pkce(client):
    authorization = client.get("/.well-known/oauth-authorization-server")
    resource = client.get("/.well-known/oauth-protected-resource/mcp")

    assert authorization.status_code == 200
    assert authorization.json()["client_id_metadata_document_supported"] is True
    assert authorization.json()["code_challenge_methods_supported"] == ["S256"]
    assert authorization.json()["token_endpoint_auth_methods_supported"] == ["none"]
    assert resource.status_code == 200
    assert resource.json()["scopes_supported"] == ["knowledge.documents.read"]


def test_generic_mcp_endpoint_advertises_oauth_metadata(client):
    response = client.post("/mcp/", json={})

    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert "resource_metadata=" in challenge
    assert "/.well-known/oauth-protected-resource/mcp" in challenge
    assert 'scope="knowledge.documents.read"' in challenge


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
        "token_type": "Bearer",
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
                "client_id": settings.AUTH_MCP_CLIENT_ID,
                "redirect_uri": "http://127.0.0.1:52817/callback",
                "state": "state-value-long-enough",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )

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
