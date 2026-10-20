"""Idempotencia durable: clave, claim único y ejecución efectiva."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from core.database.exceptions import DatabaseIntegrityError
from src.addons.automations.domain.exceptions import DuplicateEventError
from src.addons.automations.domain.repository import EventClaimRepository
from src.addons.automations.domain.schemas import (
    AutomationEventClaimCreate,
    AutomationEventClaimRead,
    AutomationExecutionRead,
    EventClaimResult,
    EventClaimStatus,
)
from src.addons.automations.domain.services import IdempotencyService
from src.addons.automations.runtime.idempotency import build_event_key


def _claim() -> AutomationEventClaimRead:
    now = datetime.now(timezone.utc)
    return AutomationEventClaimRead(
        uid=uuid4(),
        automation_id=1,
        automation_version_id=2,
        trigger_id="webhook",
        event_key="evt-1",
        status=EventClaimStatus.CLAIMED,
        claimed_at=now,
        expires_at=None,
        execution_id=None,
        created_at=now,
        updated_at=now,
    )


def _execution() -> AutomationExecutionRead:
    now = datetime.now(timezone.utc)
    return AutomationExecutionRead(
        uid=uuid4(),
        id=10,
        automation_id=1,
        automation_version_id=2,
        mode="live",
        trigger_id="webhook",
        trigger_type="webhook",
        event_id="evt-1",
        dedupe_key="key",
        status="queued",
        error_type=None,
        error_message=None,
        started_at=None,
        finished_at=None,
        lock_expires_at=None,
        created_at=now,
        updated_at=now,
    )


def test_event_key_namespaces_test_and_live() -> None:
    test_key = build_event_key("test", 1, 2, "webhook", "evt-1")
    live_key = build_event_key("live", 1, 2, "webhook", "evt-1")
    assert test_key != live_key
    assert test_key == "test:1:2:webhook:evt-1"


@pytest.mark.asyncio
async def test_claim_event_creates_execution_once() -> None:
    service = IdempotencyService()
    claim = _claim()
    execution = _execution()
    service.EventClaimRepository = AsyncMock()
    service.EventClaimRepository.claim.return_value = EventClaimResult(claim=claim, created=True)
    service.EventClaimRepository.update.return_value = claim
    service.ExecutionRepository = AsyncMock()
    service.ExecutionRepository.create.return_value = execution

    value, error = await service.claim_event(
        automation_id=1,
        automation_version_id=2,
        mode="live",
        trigger_id="webhook",
        trigger_type="webhook",
        event_key="evt-1",
    )

    assert error is None
    assert value == execution
    service.EventClaimRepository.update.assert_awaited_once()


@pytest.mark.asyncio
async def test_claim_event_rejects_duplicate_without_execution() -> None:
    service = IdempotencyService()
    service.EventClaimRepository = AsyncMock()
    service.EventClaimRepository.claim.return_value = EventClaimResult(
        claim=_claim(), created=False
    )
    service.ExecutionRepository = AsyncMock()

    value, error = await service.claim_event(
        automation_id=1,
        automation_version_id=2,
        mode="live",
        trigger_id="webhook",
        trigger_type="webhook",
        event_key="evt-1",
    )

    assert value is None
    assert isinstance(error, DuplicateEventError)
    service.ExecutionRepository.create.assert_not_called()


async def test_claim_falls_back_to_existing_row_on_integrity_error() -> None:
    """El `created=False` de la DB llega por la rama de unique violation."""
    repo = EventClaimRepository()
    existing = _claim()
    repo.create = AsyncMock(side_effect=DatabaseIntegrityError("uq_automation_event_claims_key"))
    repo.get_by_key = AsyncMock(return_value=existing)

    result = await repo.claim(
        AutomationEventClaimCreate(
            automation_id=1,
            automation_version_id=2,
            trigger_id="webhook",
            event_key="live:1:2:webhook:evt-1",
        )
    )

    assert result.created is False
    assert result.claim.uid == existing.uid


class _UniqueClaimStore:
    """Emula el unique constraint de `automation_event_claims` bajo asyncio."""

    def __init__(self) -> None:
        self.rows: dict[str, AutomationEventClaimRead] = {}
        self.lock = asyncio.Lock()

    async def claim(self, payload: AutomationEventClaimCreate) -> EventClaimResult:
        async with self.lock:
            existing = self.rows.get(payload.event_key)
            if existing is not None:
                return EventClaimResult(claim=existing, created=False)
            created = _claim()
            created = created.model_copy(update={"event_key": payload.event_key})
            self.rows[payload.event_key] = created
            return EventClaimResult(claim=created, created=True)

    async def update(self, claim_uid, changes) -> AutomationEventClaimRead:  # type: ignore[no-untyped-def]
        return next(row for row in self.rows.values() if row.uid == claim_uid)


@pytest.mark.asyncio
async def test_concurrent_claim_event_creates_one_execution() -> None:
    service = IdempotencyService()
    store = _UniqueClaimStore()
    service.EventClaimRepository = cast(EventClaimRepository, store)
    service.ExecutionRepository = AsyncMock()
    service.ExecutionRepository.create.side_effect = lambda *a, **k: _execution()

    results = await asyncio.gather(
        *(
            service.claim_event(
                automation_id=1,
                automation_version_id=2,
                mode="live",
                trigger_id="webhook",
                trigger_type="webhook",
                event_key="evt-concurrent",
            )
            for _ in range(20)
        )
    )

    assert service.ExecutionRepository.create.await_count == 1
    assert sum(1 for value, error in results if error is None) == 1
    assert sum(1 for _, error in results if isinstance(error, DuplicateEventError)) == 19
