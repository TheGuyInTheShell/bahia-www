from datetime import datetime, timedelta, timezone
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.modules.auth.client_sessions.models import ClientSession
from src.modules.auth.client_sessions.repository import ClientSessionRepository
from src.modules.auth.client_sessions.schemas import CreateClientSession


@pytest.mark.asyncio
async def test_get_active_by_sid_excludes_revoked_expired_and_unknown_sessions():
    now = datetime.now(timezone.utc)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        table = cast(Table, ClientSession.__table__)
        await connection.run_sync(table.create)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as db:
            db.add_all(
                [
                    ClientSession(
                        sid="active",
                        client_id="bahia-web",
                        user_id=1,
                        refresh_hash="a" * 64,
                        expires_at=now + timedelta(hours=1),
                    ),
                    ClientSession(
                        sid="revoked",
                        client_id="bahia-web",
                        user_id=1,
                        refresh_hash="b" * 64,
                        expires_at=now + timedelta(hours=1),
                        revoked_at=now,
                    ),
                    ClientSession(
                        sid="expired",
                        client_id="bahia-web",
                        user_id=1,
                        refresh_hash="c" * 64,
                        expires_at=now - timedelta(hours=1),
                    ),
                ]
            )
            await db.commit()
            repository = ClientSessionRepository()

            active = await repository.get_active_by_sid("active", now=now, db=db)
            assert active is not None and active.sid == "active"
            assert await repository.get_active_by_sid("revoked", now=now, db=db) is None
            assert await repository.get_active_by_sid("expired", now=now, db=db) is None
            assert await repository.get_active_by_sid("unknown", now=now, db=db) is None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_create_client_session_commits_hashed_refresh_credential():
    db = Mock()
    db.add = Mock(side_effect=lambda session: setattr(session, "id", 4))
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    data = CreateClientSession(
        sid="session-abc",
        client_id="bahia-cli",
        user_id=23,
        refresh_hash="b" * 64,
        expires_at=datetime.now(timezone.utc),
    )

    stored = await ClientSessionRepository().create(data=data, db=db)

    assert stored.sid == "session-abc"
    assert stored.refresh_hash == "b" * 64
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_revocation_is_atomic_and_committed():
    db = Mock()
    db.execute = AsyncMock(return_value=Mock(rowcount=1))
    db.commit = AsyncMock()

    revoked = await ClientSessionRepository().revoke_by_sid(
        "session-abc",
        now=datetime.now(timezone.utc),
        db=db,
    )

    assert revoked
    db.commit.assert_awaited_once()
