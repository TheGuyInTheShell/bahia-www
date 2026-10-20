"""The `(value, error)` decorator must roll back the session, not a business method.

`handle_service_errors` rolls back by duck-typing on `hasattr(arg, "rollback")`.
`args[0]` is `self`, and a service may expose a *business* method named
`rollback` — `AutomationService.rollback` does.

The damage is not a wrong status code: the error was still returned. It is that
the recovery path called `self.rollback()` with no arguments, that raised a
`TypeError`, and that `TypeError` landed in the decorator's own
`except Exception` branch, which called `self.rollback()` again. Every recovery
chained another exception onto the previous one — around 150 nested handler
invocations and ERROR log lines per failing call — and the session the handler
existed to roll back never was.
"""

from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from core.lib.decorators.exceptions import BaseError, handle_service_errors


class BoomError(BaseError):
    message = "Boom."
    code = "boom"
    status_code = 409


class ServiceWithABusinessRollback:
    """Same shape as `AutomationService`: a `rollback` that is not a session."""

    def __init__(self) -> None:
        self.rollback = Mock(
            side_effect=AssertionError("the decorator called the business method")
        )

    @handle_service_errors
    async def saves(self, db):
        raise BoomError()


@pytest.mark.asyncio
async def test_the_business_rollback_is_never_called() -> None:
    service = ServiceWithABusinessRollback()
    session = AsyncMock(spec=AsyncSession)

    result, error = await service.saves(db=session)

    assert service.rollback.call_count == 0
    assert result is None
    assert isinstance(error, BoomError)
    assert error.status_code == 409


@pytest.mark.asyncio
async def test_the_session_is_rolled_back_exactly_once() -> None:
    session = AsyncMock(spec=AsyncSession)

    await ServiceWithABusinessRollback().saves(db=session)

    session.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_an_unexpected_error_still_becomes_a_system_error() -> None:
    class Service:
        def __init__(self) -> None:
            self.rollback = Mock(
                side_effect=AssertionError("the decorator called the business method")
            )

        @handle_service_errors
        async def saves(self, db):
            raise ValueError("driver is down")

    service = Service()
    session = AsyncMock(spec=AsyncSession)

    result, error = await service.saves(db=session)

    assert service.rollback.call_count == 0
    assert result is None
    assert isinstance(error, BaseError)
    assert error.code == "SYSTEM_ERROR"
    session.rollback.assert_awaited_once()


def test_a_sync_method_with_the_same_shape_recovers_once_too() -> None:
    """`handle_sync_errors` shares the recovery loop, so it needs the same guard."""
    from core.lib.decorators.exceptions import handle_sync_errors

    class Service:
        def __init__(self) -> None:
            self.rollback = Mock(
                side_effect=AssertionError("the decorator called the business method")
            )

        @handle_sync_errors
        def saves(self, db):
            raise BoomError()

    service = Service()

    result, error = service.saves(db=Mock())

    assert service.rollback.call_count == 0
    assert result is None
    assert isinstance(error, BoomError)
