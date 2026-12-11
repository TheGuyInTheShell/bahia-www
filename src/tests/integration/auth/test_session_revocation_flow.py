"""End-to-end session lifecycle over the real JWT/service logic.

The repository is in-memory so the test exercises issuance, rotation,
replay rejection, selective revocation and socket disconnection without a
database.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import asyncio
from types import SimpleNamespace
from typing import cast

import pytest

from src.modules.auth.client_sessions import services as services_module
from src.modules.auth.client_sessions.repository import ClientSessionRepository
from src.modules.auth.client_sessions.services import (
    ClientSessionService,
    WEB_CLIENT_ID,
)
from src.modules.auth.services import AuthService


@dataclass
class Row:
    sid: str
    client_id: str
    user_id: int
    refresh_hash: str
    expires_at: datetime
    revoked_at: datetime | None = None


class InMemorySessions:
    def __init__(self) -> None:
        self.rows: dict[str, Row] = {}

    async def create(self, data):
        self.rows[data.sid] = Row(
            sid=data.sid,
            client_id=data.client_id,
            user_id=data.user_id,
            refresh_hash=data.refresh_hash,
            expires_at=data.expires_at,
        )

    async def get_active_by_refresh_hash(self, refresh_hash):
        for row in self.rows.values():
            if row.refresh_hash == refresh_hash and row.revoked_at is None:
                return row
        return None

    async def rotate(self, old_refresh_hash, new_refresh_hash, expires_at):
        for row in self.rows.values():
            if row.refresh_hash == old_refresh_hash and row.revoked_at is None:
                row.refresh_hash = new_refresh_hash
                row.expires_at = expires_at
                return True
        return False

    async def get_active_by_sid(self, sid, now):
        row = self.rows.get(sid)
        if row is None or row.revoked_at is not None or row.expires_at <= now:
            return None
        return row

    async def revoke_by_sid(self, sid, now):
        row = self.rows.get(sid)
        if row is None or row.revoked_at is not None:
            return False
        row.revoked_at = now
        return True


def make_service() -> tuple[ClientSessionService, InMemorySessions, AuthService]:
    auth = AuthService()
    repository = InMemorySessions()
    service = ClientSessionService()
    service.AuthService = auth
    service.ClientSessionRepository = cast(ClientSessionRepository, repository)
    return service, repository, auth


@pytest.mark.asyncio
async def test_revoking_one_session_keeps_the_other_alive(monkeypatch):
    service, repository, auth = make_service()
    user = SimpleNamespace(
        id=17,
        username="alice",
        email="alice@example.test",
        role="member",
        full_name="Alice",
    )
    disconnected: list[str] = []

    async def fake_disconnect(session_id: str) -> int:
        disconnected.append(session_id)
        return 0

    monkeypatch.setattr(
        services_module, "disconnect_session_sockets", fake_disconnect
    )

    first = await service.issue_tokens(user, WEB_CLIENT_ID)
    second = await service.issue_tokens(user, WEB_CLIENT_ID)
    first_payload, _ = auth.decode_token(first.access_token)
    second_payload, _ = auth.decode_token(second.access_token)
    assert first_payload is not None and second_payload is not None
    first_sid = first_payload.sid
    second_sid = second_payload.sid
    assert first_sid and second_sid and first_sid != second_sid
    assert await service.is_active(first_sid) is True
    assert await service.is_active(second_sid) is True

    rotated = await service.rotate_tokens(first.refresh_token, WEB_CLIENT_ID)
    assert rotated is not None
    rotated_payload, _ = auth.decode_token(rotated.access_token)
    assert rotated_payload is not None and rotated_payload.sid == first_sid

    # The consumed refresh token cannot mint another pair.
    assert await service.rotate_tokens(first.refresh_token, WEB_CLIENT_ID) is None

    assert await service.revoke(rotated.refresh_token, WEB_CLIENT_ID) is True
    assert await service.is_active(first_sid) is False
    assert await service.is_active(second_sid) is True
    assert disconnected == [first_sid]
    assert repository.rows[first_sid].revoked_at is not None
    assert repository.rows[second_sid].revoked_at is None


@pytest.mark.asyncio
async def test_revoking_access_token_revokes_its_client_session(monkeypatch):
    service, _, auth = make_service()
    user = SimpleNamespace(
        id=17,
        username="alice",
        email="alice@example.test",
        role="member",
        full_name="Alice",
    )
    disconnected: list[str] = []

    async def fake_disconnect(session_id: str) -> int:
        disconnected.append(session_id)
        return 0

    monkeypatch.setattr(
        services_module, "disconnect_session_sockets", fake_disconnect
    )

    tokens = await service.issue_tokens(user, WEB_CLIENT_ID)
    payload, _ = auth.decode_token(tokens.access_token)
    assert payload is not None and payload.sid

    assert await service.revoke(tokens.access_token, WEB_CLIENT_ID) is True
    assert await service.is_active(payload.sid) is False
    assert await service.rotate_tokens(tokens.refresh_token, WEB_CLIENT_ID) is None
    assert disconnected == [payload.sid]


@pytest.mark.asyncio
async def test_concurrent_rotation_lets_exactly_one_request_win(monkeypatch):
    service, _, _ = make_service()
    user = SimpleNamespace(
        id=17,
        username="alice",
        email="alice@example.test",
        role="member",
        full_name="Alice",
    )

    async def fake_disconnect(session_id: str) -> int:
        return 0

    monkeypatch.setattr(
        services_module, "disconnect_session_sockets", fake_disconnect
    )
    issued = await service.issue_tokens(user, WEB_CLIENT_ID)

    results = await asyncio.gather(
        service.rotate_tokens(issued.refresh_token, WEB_CLIENT_ID),
        service.rotate_tokens(issued.refresh_token, WEB_CLIENT_ID),
    )

    assert sum(result is not None for result in results) == 1


@pytest.mark.asyncio
async def test_legacy_stateless_access_token_has_no_session(monkeypatch):
    service, _, auth = make_service()
    disconnected: list[str] = []

    async def fake_disconnect(session_id: str) -> int:
        disconnected.append(session_id)
        return 0

    monkeypatch.setattr(
        services_module, "disconnect_session_sockets", fake_disconnect
    )
    legacy_access, error = auth.create_token(
        data={"sub": "alice", "id": 17, "role": "member"}
    )
    assert error is None and legacy_access is not None
    legacy_payload, _ = auth.decode_token(legacy_access)
    assert legacy_payload is not None and legacy_payload.sid is None

    assert await service.is_active(legacy_payload.sid) is False
