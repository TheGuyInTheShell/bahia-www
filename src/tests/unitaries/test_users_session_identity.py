"""Identity resolution must reject tokens whose server-side session ended."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.modules.users.services import UsersService


def make_service(active: bool) -> UsersService:
    service = object.__new__(UsersService)
    service.AuthService = SimpleNamespace(
        decode_token=lambda token: (
            SimpleNamespace(sub="alice", type="access", sid="session-abc"),
            None,
        )
    )
    service.UsersRepository = AsyncMock()
    service.UsersRepository.get_by_username.return_value = SimpleNamespace(
        id=7, username="alice"
    )
    service.ClientSessionService = SimpleNamespace(
        is_active=AsyncMock(return_value=active)
    )
    return service


@pytest.mark.asyncio
async def test_get_current_user_api_accepts_an_active_session():
    service = make_service(active=True)

    user, error = await service.get_current_user_api(token="access.jwt", db=None)

    assert error is None
    assert user is not None and user.id == 7


@pytest.mark.asyncio
async def test_get_current_user_api_rejects_a_revoked_session():
    service = make_service(active=False)

    user, error = await service.get_current_user_api(token="access.jwt", db=None)

    assert user is None
    assert error is not None
    service.UsersRepository.get_by_username.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_current_user_app_rejects_a_revoked_session():
    service = make_service(active=False)
    request = SimpleNamespace(cookies={"access_token": "access.jwt"})

    user, error = await service.get_current_user_app(request=request, db=None)

    assert user is None
    assert error is not None
