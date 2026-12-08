from datetime import datetime, timezone
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest

from src.modules.auth.client_sessions.services import ClientSessionService
from src.modules.auth.services import AuthService


@pytest.mark.asyncio
async def test_issue_tokens_binds_one_sid_to_both_tokens_and_persists_it():
    auth = AuthService()
    repository = AsyncMock()
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository
    user = SimpleNamespace(
        id=17,
        username="alice",
        email="alice@example.test",
        role="member",
        full_name="Alice",
    )

    response = await service.issue_tokens(user, "bahia-web")

    access_payload, access_error = auth.decode_token(response.access_token)
    refresh_payload, refresh_error = auth.decode_token(response.refresh_token)
    assert access_error is None and refresh_error is None
    assert access_payload is not None and refresh_payload is not None
    assert access_payload.sid
    assert access_payload.sid == refresh_payload.sid
    assert access_payload.client_id == refresh_payload.client_id == "bahia-web"
    saved = repository.create.await_args.kwargs["data"]
    assert saved.sid == access_payload.sid


@pytest.mark.asyncio
async def test_issue_tokens_persists_mcp_scope_in_access_and_refresh_tokens():
    auth = AuthService()
    repository = AsyncMock()
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository
    user = SimpleNamespace(
        id=17,
        username="alice",
        email="alice@example.test",
        role="member",
        full_name="Alice",
    )

    response = await service.issue_tokens(
        user,
        "https://opencode.ai/oauth/opencode/client.json",
        scope="knowledge.documents.read",
    )

    access_payload, _ = auth.decode_token(response.access_token)
    refresh_payload, _ = auth.decode_token(response.refresh_token)
    assert access_payload is not None and refresh_payload is not None
    assert access_payload.scope == refresh_payload.scope == "knowledge.documents.read"


@pytest.mark.asyncio
async def test_rotate_tokens_preserves_session_id_and_rejects_replay():
    auth = AuthService()
    now = int(datetime.now(timezone.utc).timestamp())
    old_refresh, error = auth.create_refresh_token(
        {
            "sub": "alice",
            "id": 17,
            "email": "alice@example.test",
            "role": "member",
            "full_name": "Alice",
            "client_id": "bahia-extension",
            "sid": "session-abc",
            "scope": "knowledge.documents.read",
        }
    )
    assert error is None and old_refresh is not None
    active_session = SimpleNamespace(
        user_id=17,
        sid="session-abc",
        expires_at=datetime.fromtimestamp(now + 3600, tz=timezone.utc),
    )
    repository = AsyncMock()
    repository.get_active_by_refresh_hash.side_effect = [active_session, None]
    repository.rotate.return_value = True
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository

    rotated = await service.rotate_tokens(old_refresh, "bahia-extension")

    assert rotated is not None
    new_access, _ = auth.decode_token(rotated.access_token)
    new_refresh, _ = auth.decode_token(rotated.refresh_token)
    assert new_access is not None and new_refresh is not None
    assert new_access.sid == new_refresh.sid == "session-abc"
    assert new_access.scope == new_refresh.scope == "knowledge.documents.read"
    assert repository.rotate.await_args.kwargs["old_refresh_hash"] != old_refresh
    assert await service.rotate_tokens(old_refresh, "bahia-extension") is None


@pytest.mark.asyncio
async def test_is_active_requires_an_unrevoked_unexpired_session():
    repository = AsyncMock()
    service = ClientSessionService()
    service.AuthService = AuthService()
    service.ClientSessionRepository = repository

    repository.get_active_by_sid.return_value = SimpleNamespace(
        sid="session-abc",
        user_id=17,
    )
    assert await service.is_active("session-abc") is True

    repository.get_active_by_sid.return_value = None
    assert await service.is_active("revoked-session") is False
    assert await service.is_active(None) is False


def test_consecutive_refresh_tokens_are_unique_even_within_one_second():
    auth = AuthService()
    claims = {
        "sub": "alice",
        "id": 17,
        "role": "member",
        "client_id": "bahia-web",
        "sid": "session-abc",
    }

    first, first_error = auth.create_refresh_token(claims)
    second, second_error = auth.create_refresh_token(claims)

    assert first_error is None and second_error is None
    assert first != second


@pytest.mark.asyncio
async def test_revoke_disconnects_the_sockets_of_the_revoked_session(monkeypatch):
    from src.modules.auth.client_sessions import services as services_module

    auth = AuthService()
    token, error = auth.create_refresh_token(
        {
            "sub": "alice",
            "id": 17,
            "email": "alice@example.test",
            "role": "member",
            "full_name": "Alice",
            "client_id": "bahia-web",
            "sid": "session-abc",
        }
    )
    assert error is None and token is not None
    repository = AsyncMock()
    repository.revoke_by_sid.return_value = True
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository
    disconnected: list[str] = []

    async def fake_disconnect(session_id: str) -> int:
        disconnected.append(session_id)
        return 1

    monkeypatch.setattr(
        services_module, "disconnect_session_sockets", fake_disconnect
    )

    assert await service.revoke(token, "bahia-web") is True
    assert disconnected == ["session-abc"]


@pytest.mark.asyncio
async def test_revoke_uses_the_session_id_so_a_rotated_hash_still_logs_out(
    monkeypatch,
):
    from src.modules.auth.client_sessions import services as services_module

    auth = AuthService()
    stale_token, error = auth.create_refresh_token(
        {
            "sub": "alice",
            "id": 17,
            "role": "member",
            "client_id": "bahia-web",
            "sid": "session-abc",
        }
    )
    assert error is None and stale_token is not None
    repository = AsyncMock()
    repository.revoke_by_sid.return_value = True
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository
    disconnected: list[str] = []

    async def fake_disconnect(session_id: str) -> int:
        disconnected.append(session_id)
        return 1

    monkeypatch.setattr(
        services_module, "disconnect_session_sockets", fake_disconnect
    )

    assert await service.revoke(stale_token, "bahia-web") is True
    repository.revoke_by_sid.assert_awaited_once()
    assert repository.revoke_by_sid.await_args.args[0] == "session-abc"
    assert disconnected == ["session-abc"]


@pytest.mark.asyncio
async def test_revoke_does_not_disconnect_sockets_when_nothing_changed(monkeypatch):
    from src.modules.auth.client_sessions import services as services_module

    auth = AuthService()
    token, _ = auth.create_refresh_token(
        {
            "sub": "alice",
            "id": 17,
            "client_id": "bahia-web",
            "sid": "session-abc",
        }
    )
    repository = AsyncMock()
    repository.revoke_by_sid.return_value = False
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository
    disconnected: list[str] = []

    async def fake_disconnect(session_id: str) -> int:
        disconnected.append(session_id)
        return 1

    monkeypatch.setattr(
        services_module, "disconnect_session_sockets", fake_disconnect
    )

    assert token is not None
    assert await service.revoke(token, "bahia-web") is False
    assert disconnected == []


@pytest.mark.asyncio
async def test_issue_tokens_stores_only_refresh_hash_and_returns_bearer_pair():
    auth = SimpleNamespace(
        create_token=lambda data: ("access.jwt", None),
        create_refresh_token=lambda data: ("refresh.jwt", None),
        decode_token=lambda token: (
            SimpleNamespace(exp=int(datetime.now(timezone.utc).timestamp()) + 3600),
            None,
        ),
    )
    repository = AsyncMock()
    service = ClientSessionService()
    service.AuthService = cast(AuthService, auth)
    service.ClientSessionRepository = repository
    user = SimpleNamespace(
        id=17,
        username="alice",
        email="alice@example.test",
        role="member",
        full_name="Alice",
    )

    response = await service.issue_tokens(user, "bahia-extension")

    assert response.access_token == "access.jwt"
    assert response.refresh_token == "refresh.jwt"
    assert response.token_type == "Bearer"
    saved = repository.create.await_args.kwargs["data"]
    assert saved.refresh_hash != "refresh.jwt"
    assert saved.user_id == 17


@pytest.mark.asyncio
async def test_rotate_tokens_requires_active_refresh_session_and_rotates_hash():
    now = int(datetime.now(timezone.utc).timestamp())
    old_payload = SimpleNamespace(
        exp=now + 3600,
        type="refresh",
        client_id="bahia-extension",
        id=17,
        sub="alice",
        email="alice@example.test",
        role="member",
        full_name="Alice",
        sid="session-abc",
    )
    access_payload = SimpleNamespace(exp=now + 3600)
    new_refresh_payload = SimpleNamespace(exp=now + 7200)
    auth = SimpleNamespace(
        decode_token=lambda token: (
            old_payload if token == "old-refresh" else access_payload if token == "new-access" else new_refresh_payload,
            None,
        ),
        create_token=lambda data: ("new-access", None),
        create_refresh_token=lambda data: ("new-refresh", None),
    )
    repository = AsyncMock()
    repository.get_active_by_refresh_hash.return_value = SimpleNamespace(
        user_id=17,
        sid="session-abc",
        expires_at=datetime.fromtimestamp(now + 3600, tz=timezone.utc),
    )
    repository.rotate.return_value = True
    repository.revoke_by_sid.return_value = True
    service = ClientSessionService()
    service.AuthService = cast(AuthService, auth)
    service.ClientSessionRepository = repository

    response = await service.rotate_tokens("old-refresh", "bahia-extension")

    assert response is not None
    assert response.refresh_token == "new-refresh"
    repository.rotate.assert_awaited_once()
    assert repository.rotate.await_args.kwargs["old_refresh_hash"] != "old-refresh"
    assert repository.rotate.await_args.kwargs["new_refresh_hash"] != "new-refresh"


@pytest.mark.asyncio
async def test_real_jwt_refresh_rotation_preserves_client_id_claim():
    auth = AuthService()
    claims = {
        "sub": "alice",
        "id": 17,
        "email": "alice@example.test",
        "role": "member",
        "full_name": "Alice",
        "client_id": "bahia-extension",
        "sid": "session-abc",
    }
    refresh_token, error = auth.create_refresh_token(claims)
    assert error is None
    assert refresh_token is not None

    now = int(datetime.now(timezone.utc).timestamp())
    repository = AsyncMock()
    repository.get_active_by_refresh_hash.return_value = SimpleNamespace(
        user_id=17,
        sid="session-abc",
        expires_at=datetime.fromtimestamp(now + 3600, tz=timezone.utc),
    )
    repository.rotate.return_value = True
    repository.revoke_by_sid.return_value = True
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository

    rotated = await service.rotate_tokens(refresh_token, "bahia-extension")

    assert rotated is not None
    assert rotated.token_type == "Bearer"
    repository.rotate.assert_awaited_once()
    assert await service.revoke(rotated.refresh_token, "bahia-extension") is True
    repository.revoke_by_sid.assert_awaited_once()
