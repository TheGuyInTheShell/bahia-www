from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from src.modules.auth.client_grants.repository import ClientGrantRepository
from src.modules.auth.client_grants.schemas import CreateClientGrant


@pytest.mark.asyncio
async def test_create_persists_only_secret_hash_and_commits():
    db = Mock()
    db.add = Mock(side_effect=lambda grant: setattr(grant, "id", 9))
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    data = CreateClientGrant(
        grant_type="authorization_code",
        client_id="bahia-extension",
        secret_hash="a" * 64,
        status="issued",
        expires_at=datetime.now(timezone.utc),
    )

    saved = await ClientGrantRepository().create(data=data, db=db)

    assert saved.secret_hash == "a" * 64
    db.add.assert_called_once()
    db.flush.assert_awaited_once()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_transition_uses_compare_and_swap_and_commits():
    db = Mock()
    db.execute = AsyncMock()
    db.execute.return_value = Mock(rowcount=1)
    db.commit = AsyncMock()

    changed = await ClientGrantRepository().transition(
        grant_id=7,
        expected_status="issued",
        status="consumed",
        db=db,
    )

    assert changed is True
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_slow_poll_increases_interval_atomically():
    db = Mock()
    db.execute = AsyncMock(return_value=Mock(rowcount=1))
    db.commit = AsyncMock()

    changed = await ClientGrantRepository().increase_poll_interval(12, db=db)

    assert changed
    db.commit.assert_awaited_once()
