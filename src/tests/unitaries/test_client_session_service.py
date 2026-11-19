from datetime import datetime, timezone
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest

from src.modules.auth.client_sessions.services import ClientSessionService
from src.modules.auth.services import AuthService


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
        user_id=17, expires_at=datetime.fromtimestamp(now + 3600, tz=timezone.utc)
    )
    repository.rotate.return_value = True
    repository.revoke.return_value = True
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
    }
    refresh_token, error = auth.create_refresh_token(claims)
    assert error is None
    assert refresh_token is not None

    now = int(datetime.now(timezone.utc).timestamp())
    repository = AsyncMock()
    repository.get_active_by_refresh_hash.return_value = SimpleNamespace(
        user_id=17, expires_at=datetime.fromtimestamp(now + 3600, tz=timezone.utc)
    )
    repository.rotate.return_value = True
    repository.revoke.return_value = True
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = repository

    rotated = await service.rotate_tokens(refresh_token, "bahia-extension")

    assert rotated is not None
    assert rotated.token_type == "Bearer"
    repository.rotate.assert_awaited_once()
    assert await service.revoke(rotated.refresh_token, "bahia-extension") is True
    repository.revoke.assert_awaited_once()
