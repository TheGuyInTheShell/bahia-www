from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from src.modules.auth.client_sessions.repository import ClientSessionRepository
from src.modules.auth.client_sessions.schemas import CreateClientSession


@pytest.mark.asyncio
async def test_create_client_session_commits_hashed_refresh_credential():
    db = Mock()
    db.add = Mock(side_effect=lambda session: setattr(session, "id", 4))
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    data = CreateClientSession(
        client_id="bahia-cli",
        user_id=23,
        refresh_hash="b" * 64,
        expires_at=datetime.now(timezone.utc),
    )

    stored = await ClientSessionRepository().create(data=data, db=db)

    assert stored.refresh_hash == "b" * 64
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_revocation_is_atomic_and_committed():
    db = Mock()
    db.execute = AsyncMock(return_value=Mock(rowcount=1))
    db.commit = AsyncMock()

    revoked = await ClientSessionRepository().revoke(
        refresh_hash="b" * 64,
        now=datetime.now(timezone.utc),
        db=db,
    )

    assert revoked
    db.commit.assert_awaited_once()
