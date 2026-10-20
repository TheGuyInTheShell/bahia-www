"""Regression tests for the automation audit findings."""

from __future__ import annotations

from typing import Any, cast
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest

from src.addons.automations.domain.types import JsonObject, NodeEnvelope
from src.addons.automations.domain.secrets import protect_definition, restore_definition
from src.addons.automations.domain.exceptions import (
    ExecutionNotCancellableError,
    ExecutionNotFoundError,
)
from src.addons.automations.domain.services import AutomationService
from src.addons.automations.domain.services import IdempotencyService
from src.addons.automations.domain.repository import AutomationVersionRepository
from src.addons.automations.domain.schemas import (
    AutomationEventClaimRead,
    AutomationExecutionRead,
    AutomationRead,
    AutomationVersionRead,
    EventClaimResult,
    EventClaimStatus,
)
from datetime import datetime, timezone
from src.addons.automations.nodes.http import HttpRequestNode
from src.addons.automations.runtime.contracts import NodeContext
from src.addons.automations.runtime.graph import GraphValidationError, compile_graph
from src.addons.automations.tests.conftest import register_builtins
from src.addons.automations.triggers.manual import ManualTrigger
from src.addons.automations.triggers.cron import CronTrigger
from src.addons.automations.triggers.webhook import (
    WebhookTrigger,
    register_signature_validator,
)
from src.addons.automations.runtime import intake


def _context(config: dict[str, object]) -> NodeContext:
    return NodeContext(
        config=cast(JsonObject, config),
        mode="test",
        automation_id="automation-1",
        version_id="version-1",
        execution_id="execution-1",
        allowed_ports=["output", "error"],
    )


def _envelope() -> NodeEnvelope:
    return {"data": [], "error": None}


@pytest.mark.asyncio
async def test_http_node_rejects_private_destination_before_transport() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await HttpRequestNode(client).execute(
            _context({"url": "http://127.0.0.1:8080/admin"}), _envelope()
        )

    assert result["selected_ports"] == ["error"]
    assert calls == []


def test_publish_graph_rejects_a_component_disconnected_from_a_trigger() -> None:
    register_builtins()

    with pytest.raises(GraphValidationError, match="node_unreachable"):
        compile_graph(
            {
                "schema_version": 1,
                "nodes": [
                    {"id": "trigger", "type": "manual", "is_trigger": True, "config": {}},
                    {"id": "done", "type": "finish", "config": {}},
                    {
                        "id": "orphan",
                        "type": "http_request",
                        "config": {"url": "https://example.com"},
                    },
                ],
                "edges": [
                    {
                        "source": "trigger",
                        "target": "done",
                        "source_port": "output",
                        "target_port": "input",
                    }
                ],
            },
            require_trigger=True,
            require_reachable=True,
        )


@pytest.mark.asyncio
async def test_manual_trigger_uses_configured_event_key_field() -> None:
    normalized = await ManualTrigger().normalize(
        {"custom_id": "custom-1", "event_id": "legacy-1"},
        {"event_key_field": "custom_id"},
    )

    assert normalized["event_key"] == "custom-1"


@pytest.mark.asyncio
async def test_webhook_uses_the_configured_signature_validator() -> None:
    register_signature_validator("regression-allow", lambda event: event.get("ok") is True)
    trigger = WebhookTrigger()

    normalized = await trigger.normalize(
        {"id": "event-1", "ok": True},
        {"signature_validator": "regression-allow"},
    )
    assert normalized["event_key"] == "event-1"

    with pytest.raises(ValueError, match="signature rejected"):
        await trigger.normalize(
            {"id": "event-2", "ok": False},
            {"signature_validator": "regression-allow"},
        )


def test_definition_secrets_are_encrypted_at_rest_and_restored_for_execution() -> None:
    definition = {
        "schema_version": 1,
        "nodes": [{"config": {"headers": {"Authorization": "Bearer secret"}}}],
    }

    stored = protect_definition(definition)
    stored_object = cast(Any, stored)

    assert stored != definition
    assert stored_object["nodes"][0]["config"]["headers"]["Authorization"].startswith("enc:")
    assert restore_definition(stored) == definition


@pytest.mark.asyncio
async def test_draft_reads_redact_secrets_while_storage_keeps_ciphertext() -> None:
    service = AutomationService()
    automation = SimpleNamespace(id=1, owner_id=1, uid=uuid4())
    definition = {
        "schema_version": 1,
        "headers": {"Authorization": "Bearer secret"},
    }
    stored_definition = protect_definition(definition)
    version = SimpleNamespace(
        state="draft",
        definition_json=stored_definition,
        editor_state_json={},
        revision=1,
    )
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = automation
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = [version]

    result, error = await service.get_draft(1, automation.uid)

    assert error is None
    assert result is not None
    assert cast(Any, result.definition)["headers"]["Authorization"] == "[redacted]"
    assert cast(Any, stored_definition)["headers"]["Authorization"].startswith("enc:")


@pytest.mark.asyncio
async def test_cancel_does_not_rewrite_a_terminal_execution() -> None:
    from src.addons.automations.domain.services import ExecutionService

    service = ExecutionService()
    service.ExecutionRepository = AsyncMock()
    service.ExecutionRepository.get_owned.return_value = SimpleNamespace(status="completed")

    result, error = await service.cancel(1, uuid4())

    assert result is None
    assert isinstance(error, ExecutionNotCancellableError)
    service.ExecutionRepository.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_execution_lookup_rejects_a_mismatched_nested_automation() -> None:
    from src.addons.automations.domain.services import ExecutionService

    service = ExecutionService()
    automation = SimpleNamespace(id=1, owner_id=1, uid=uuid4())
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = automation
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    service.ExecutionRepository = AsyncMock()
    service.ExecutionRepository.get_owned.return_value = SimpleNamespace(automation_id=2)

    result, error = await service.get_owned(1, uuid4(), automation.uid)

    assert result is None
    assert isinstance(error, ExecutionNotFoundError)


@pytest.mark.asyncio
async def test_live_claim_uses_a_unique_payload_cache_key() -> None:
    service = IdempotencyService()
    now = datetime.now(timezone.utc)
    claim = AutomationEventClaimRead(
        uid=uuid4(),
        automation_id=1,
        automation_version_id=2,
        trigger_id="webhook",
        event_key="live:1:2:webhook:event-1",
        status=EventClaimStatus.CLAIMED,
        claimed_at=now,
        expires_at=None,
        execution_id=None,
        created_at=now,
        updated_at=now,
    )
    execution = AutomationExecutionRead(
        uid=uuid4(),
        id=10,
        automation_id=1,
        automation_version_id=2,
        mode="live",
        trigger_id="webhook",
        trigger_type="webhook",
        event_id="payload-key",
        dedupe_key="live:1:2:webhook:event-1",
        status="queued",
        error_type=None,
        error_message=None,
        started_at=None,
        finished_at=None,
        lock_expires_at=None,
        created_at=now,
        updated_at=now,
    )
    service.EventClaimRepository = AsyncMock()
    service.EventClaimRepository.claim.return_value = EventClaimResult(claim=claim, created=True)
    service.EventClaimRepository.update.return_value = claim
    service.ExecutionRepository = AsyncMock()
    service.ExecutionRepository.create.return_value = execution

    result, error = await service.claim_event(
        1, 2, "live", "webhook", "webhook", "event-1"
    )

    assert error is None
    assert result == execution
    payload = service.ExecutionRepository.create.await_args.args[0]
    assert payload.event_id != "event-1"


@pytest.mark.asyncio
async def test_failed_intake_refresh_fails_closed_instead_of_reusing_old_subscriptions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    intake._INDEX = cast(dict[str, list[intake.Subscription]], {"webhook": [object()]})

    class BrokenSession:
        async def __aenter__(self) -> "BrokenSession":
            raise RuntimeError("database unavailable")

        async def __aexit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(intake, "_session", lambda: BrokenSession())

    assert await intake.refresh() == 0
    assert intake.indexed_count() == 0


class _LiveSession:
    async def __aenter__(self) -> "_LiveSession":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_refresh_indexes_a_live_automation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La versión publicada se busca por `published_version_id`, así que ese id
    es su primaria: leerla del schema es leerla de donde no está."""
    now = datetime.now(timezone.utc)
    automation = AutomationRead(
        uid=uuid4(),
        id=1,
        owner_id=7,
        name="Alerta de precio",
        slug="alerta-precio",
        description=None,
        status=cast(Any, "published"),
        draft_version_id=8,
        published_version_id=7,
        is_live_enabled=True,
        created_at=now,
        updated_at=now,
    )
    version = AutomationVersionRead(
        uid=uuid4(),
        automation_id=1,
        revision=3,
        state="published",
        definition_json={
            "nodes": [
                {
                    "id": "t1",
                    "type": "p2p_price",
                    "is_trigger": True,
                    "config": {"threshold": 42.0, "direction": "above"},
                }
            ]
        },
        editor_state_json={},
        checksum="a" * 64,
        created_by=7,
        created_at=now,
        updated_at=now,
        published_at=now,
    )

    automations = AsyncMock()
    automations.list_live.return_value = [automation]
    versions = AsyncMock()
    versions.get_by_id.return_value = version
    monkeypatch.setattr(
        intake,
        "resolve",
        lambda cls: cast(Any, versions if cls is AutomationVersionRepository else automations),
    )
    monkeypatch.setattr(intake, "_session", lambda: _LiveSession())
    intake.clear()

    assert await intake.refresh() == 1

    (subscription,) = intake.subscriptions_for("p2p_price", 7)
    assert subscription.automation_id == 1
    assert subscription.version_id == 7
    assert subscription.node_id == "t1"
    intake.clear()


@pytest.mark.asyncio
async def test_cron_subscription_applies_owner_and_node_schedule_config() -> None:
    provider = SimpleNamespace(add_job=Mock(), remove_job=Mock())
    fired: list[JsonObject] = []

    async def on_event(event: JsonObject) -> None:
        fired.append(event)

    trigger = CronTrigger(provider=cast(Any, provider), on_event=on_event)
    await trigger.subscribe(
        {
            "automation_id": "automation-1",
            "version_id": "version-1",
            "revision": 1,
            "owner_id": 7,
            "config": {"trigger": "interval", "trigger_kwargs": {"seconds": 30}},
        }
    )

    provider.add_job.assert_called_once()
    callback, schedule, *_args = provider.add_job.call_args.args
    assert schedule == "interval"
    assert provider.add_job.call_args.kwargs["seconds"] == 30
    await callback()
    assert fired == [{"trigger": "cron", "user_id": 7}]
