"""T057/T058: `automation_members` y guard de acceso por capacidad."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.addons.automations.domain.schemas import AutomationMemberRead
from src.addons.automations.domain.services import SharingService
from src.addons.automations.domain.types import AccessLevel


def _member(access_level: AccessLevel, user_id: int = 2) -> Any:
    return AutomationMemberRead(
        uid=uuid4(),
        id=1,
        automation_id=10,
        user_id=user_id,
        access_level=access_level,
        invited_by=1,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


# ---------------------------------------------------------------------------
# Matriz de capacidades
# ---------------------------------------------------------------------------


def test_capability_matrix_matches_spec() -> None:
    from src.addons.automations.domain.access import CAPABILITIES, can

    assert CAPABILITIES["viewer"] == frozenset({"read"})
    assert CAPABILITIES["runner"] == frozenset({"read", "test"})
    assert CAPABILITIES["editor"] == frozenset({"read", "test", "update"})
    assert CAPABILITIES["manager"] == frozenset(
        {"read", "test", "update", "publish", "live", "manage_access"}
    )

    assert can("viewer", "read") is True
    assert can("viewer", "test") is False
    assert can("runner", "test") is True
    assert can("runner", "live") is False
    assert can("editor", "update") is True
    assert can("editor", "publish") is False
    assert can("manager", "live") is True
    assert can("manager", "manage_access") is True


def test_runner_never_gains_live_or_publish() -> None:
    from src.addons.automations.domain.access import CAPABILITIES

    runner = CAPABILITIES["runner"]
    assert "live" not in runner
    assert "publish" not in runner
    assert "manage_access" not in runner


# ---------------------------------------------------------------------------
# T057 — service
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_grant_requires_ownership() -> None:
    from src.addons.automations.domain.exceptions import AutomationForbiddenError

    service = SharingService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)

    result, error = await service.grant(1, uuid4(), 2, "viewer")

    assert result is None
    assert isinstance(error, AutomationForbiddenError)


@pytest.mark.asyncio
async def test_grant_creates_member() -> None:
    service = SharingService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=1)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.upsert.return_value = _member("editor")

    result, error = await service.grant(1, uuid4(), 2, "editor")

    assert error is None
    assert result is not None
    assert result.access_level == "editor"
    payload = service.AutomationMemberRepository.upsert.await_args.args[0]
    assert payload.access_level == "editor"
    assert payload.invited_by == 1
    assert payload.automation_id == 10


@pytest.mark.asyncio
async def test_grant_rejects_owner_as_member() -> None:
    service = SharingService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=1)
    service.AutomationMemberRepository = AsyncMock()

    result, error = await service.grant(1, uuid4(), 1, "viewer")

    assert result is None
    assert error is not None


@pytest.mark.asyncio
async def test_list_members_requires_read_capability() -> None:
    from src.addons.automations.domain.exceptions import AutomationForbiddenError

    service = SharingService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None

    result, error = await service.list_members(1, uuid4())

    assert result is None
    assert isinstance(error, AutomationForbiddenError)


@pytest.mark.asyncio
async def test_list_members_allows_any_granted_level() -> None:
    service = SharingService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = "viewer"
    service.AutomationMemberRepository.list_for_automation.return_value = [
        _member("viewer")
    ]

    result, error = await service.list_members(2, uuid4())

    assert error is None
    assert result is not None
    assert len(result) == 1


@pytest.mark.asyncio
async def test_revoke_requires_manage_access() -> None:
    from src.addons.automations.domain.exceptions import AutomationForbiddenError

    service = SharingService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = "editor"

    result, error = await service.revoke(2, uuid4(), 3)

    assert result is None
    assert isinstance(error, AutomationForbiddenError)
    service.AutomationMemberRepository.revoke.assert_not_called()


@pytest.mark.asyncio
async def test_revoke_allows_manager() -> None:
    service = SharingService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = "manager"
    service.AutomationMemberRepository.revoke.return_value = True

    result, error = await service.revoke(2, uuid4(), 3)

    assert error is None
    assert result is True
    service.AutomationMemberRepository.revoke.assert_awaited_once_with(10, 3)


# ---------------------------------------------------------------------------
# T058 — guard integrado en AutomationService
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_manager_may_read_an_automation_owned_by_someone_else() -> None:
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = "manager"

    value, error = await service.get_owned(2, uuid4())

    assert error is None
    assert value is not None


@pytest.mark.asyncio
async def test_viewer_may_not_update_an_automation() -> None:
    from src.addons.automations.domain.exceptions import AutomationForbiddenError
    from src.addons.automations.domain.schemas import AutomationUpdate
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = []
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = "viewer"

    value, error = await service.update_owned(2, uuid4(), AutomationUpdate(name="x"))

    assert value is None
    assert isinstance(error, AutomationForbiddenError)


@pytest.mark.asyncio
async def test_editor_may_save_draft_but_not_publish() -> None:
    from src.addons.automations.domain.exceptions import AutomationForbiddenError
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = []
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = "editor"

    _, error = await service.publish(2, uuid4())

    assert isinstance(error, AutomationForbiddenError)


@pytest.mark.asyncio
async def test_no_grant_keeps_ownership_only_access() -> None:
    from src.addons.automations.domain.exceptions import AutomationForbiddenError
    from src.addons.automations.domain.services import AutomationService

    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=99)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None

    value, error = await service.get_owned(2, uuid4())

    assert value is None
    assert isinstance(error, AutomationForbiddenError)


def test_automation_model_exposes_members_relationship() -> None:
    from sqlalchemy import Table, UniqueConstraint

    from src.addons.automations.domain.models import AutomationMember

    assert AutomationMember.__tablename__ == "automation_members"
    table = cast(Table, AutomationMember.__table__)
    assert {"automation_id", "user_id", "access_level", "invited_by"} <= {
        column.name for column in table.columns
    }
    unique = {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("automation_id", "user_id") in unique


def _automation(owner_id: int) -> Any:
    from src.addons.automations.domain.schemas import AutomationRead, AutomationStatus

    return AutomationRead(
        uid=uuid4(),
        id=10,
        owner_id=owner_id,
        name="demo",
        slug="demo",
        description=None,
        status=AutomationStatus.PUBLISHED,
        draft_version_id=1,
        published_version_id=2,
        is_live_enabled=True,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
