"""Persistencia y services de automatizations: DTOs, ownership y mappings."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.addons.automations.domain.exceptions import (
    AutomationForbiddenError,
    DraftInvalidError,
    ExternalTriggerInTestError,
    LiveNotEnabledError,
    TemplateNotFoundError,
)
from src.addons.automations.domain.repository import (
    AutomationRepository,
    AutomationVersionRepository,
    ExecutionRepository,
)
from src.addons.automations.domain.schemas import (
    AutomationCreate,
    AutomationExecutionRead,
    AutomationRead,
    AutomationStatus,
    AutomationTemplateCreate,
    AutomationTemplateUpdate,
    AutomationVersionRead,
)
from src.addons.automations.domain.services import (
    AutomationService,
    ExecutionService,
    TemplateService,
)
from src.addons.automations.domain.types import SCHEMA_VERSION, VersionState


def _automation(owner_id: int = 1, automation_id=None) -> AutomationRead:
    return AutomationRead(
        uid=automation_id or uuid4(),
        id=1,
        owner_id=owner_id,
        name="Test automation",
        slug="test-automation",
        description=None,
        status=AutomationStatus.DRAFT,
        draft_version_id=None,
        published_version_id=None,
        is_live_enabled=False,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _version(automation_id: int = 1, state: VersionState = "draft") -> AutomationVersionRead:
    now = datetime.now(timezone.utc)
    return AutomationVersionRead(
        uid=uuid4(),
        automation_id=automation_id,
        revision=1,
        state=state,
        definition_json={"schema_version": SCHEMA_VERSION},
        editor_state_json={},
        checksum="abc",
        created_by=1,
        created_at=now,
        updated_at=now,
        published_at=None,
    )

def test_create_schema_requires_safe_identity_and_schema_version() -> None:
    payload = AutomationCreate(
        owner_id=1,
        name="Test",
        slug="test-slug",
        definition_json={"schema_version": SCHEMA_VERSION, "nodes": []},
    )
    assert payload.slug == "test-slug"
    with pytest.raises(ValidationError):
        AutomationCreate(owner_id=1, name="", slug="bad slug")


@pytest.mark.asyncio
async def test_automation_repository_maps_orm_to_schema() -> None:
    uid = uuid4()
    now = datetime.now(timezone.utc)
    row = SimpleNamespace(
        uid=str(uid),
        id=1,
        owner_id=1,
        name="Test",
        slug="test",
        description=None,
        status="draft",
        draft_version_id=None,
        published_version_id=None,
        is_live_enabled=False,
        created_at=now,
        updated_at=now,
    )
    result = Mock()
    result.scalar_one_or_none.return_value = row
    db = AsyncMock()
    db.execute.return_value = result

    value = await AutomationRepository().get_by_uid(uid, db=db)

    assert value is not None
    assert value.uid == uid
    assert value.owner_id == 1


@pytest.mark.asyncio
async def test_version_and_execution_repositories_return_schemas() -> None:
    version_uid = uuid4()
    execution_uid = uuid4()
    now = datetime.now(timezone.utc)
    version_row = SimpleNamespace(
        uid=str(version_uid),
        automation_id=1,
        revision=1,
        state="draft",
        definition_json={"schema_version": SCHEMA_VERSION},
        editor_state_json={},
        checksum="abc",
        created_by=1,
        created_at=now,
        updated_at=now,
        published_at=None,
    )
    execution_row = SimpleNamespace(
        uid=str(execution_uid),
        id=1,
        automation_id=1,
        automation_version_id=1,
        mode="test",
        trigger_id="manual",
        trigger_type="manual",
        event_id="evt-1",
        dedupe_key=None,
        status="queued",
        error_type=None,
        error_message=None,
        started_at=None,
        finished_at=None,
        lock_expires_at=None,
        created_at=now,
        updated_at=now,
    )
    version_result = Mock()
    version_result.scalar_one_or_none.return_value = version_row
    execution_result = Mock()
    execution_result.scalar_one_or_none.return_value = execution_row
    db = AsyncMock()
    db.execute.side_effect = [version_result, execution_result]

    version = await AutomationVersionRepository().get_by_uid(version_uid, db=db)
    execution = await ExecutionRepository().get_by_uid(execution_uid, db=db)

    assert isinstance(version, AutomationVersionRead)
    assert version.uid == version_uid
    assert execution is not None
    assert execution.uid == execution_uid


@pytest.mark.asyncio
async def test_listing_automations_is_one_query_and_never_per_membership() -> None:
    """The editor's first request must not grow with the number of shares.

    `list_owned` used to fetch the owner's list, then the memberships, then one
    `get_by_id` **per membership** — and that loop compared a numeric
    `automation_id` against a set of uids, so it never matched and re-appended
    rows the first query had already returned. Two bugs, one line.
    """
    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.list_visible_to.return_value = [
        _automation(owner_id=1),
        _automation(owner_id=2),
    ]
    service.AutomationMemberRepository = AsyncMock()

    value, error = await service.list_owned(7, 100)

    assert error is None
    assert len(value or []) == 2
    # One statement, and the old per-membership one is never reached.
    service.AutomationRepository.list_visible_to.assert_awaited_once_with(7, 100)
    service.AutomationRepository.get_by_id.assert_not_awaited()
    service.AutomationMemberRepository.list_for_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_list_versions_caps_what_it_carries() -> None:
    """Every version carries its whole `definition_json`.

    This runs on every flow selection to render one revision badge, and the cap
    used to be a default buried in the repository, which meant the API contract
    said nothing about it and 100 graphs could arrive to draw a number.
    """
    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=1)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = []

    _, error = await service.list_versions(1, uuid4(), 20)

    assert error is None
    service.AutomationVersionRepository.list_for_automation.assert_awaited_once()
    assert service.AutomationVersionRepository.list_for_automation.await_args.args[1] == 20


def test_the_registry_endpoints_are_cached() -> None:
    """The palette is fetched on every page open, before anything can be drawn.

    It cannot change while the process runs *and* cannot be cached forever
    either, because a custom node type registers at runtime — so the cache is
    the endpoint's, with a TTL, not the builder's. Asserted on the decorator
    rather than on behaviour because there is no cache driver in the unit suite:
    `cached` falls through to the handler when `app.state.CACHE` is absent, and
    that fall-through is the behaviour worth pinning.
    """
    source = Path("src/addons/automations/presentation/api/controller.py").read_text(
        encoding="utf-8"
    )

    for endpoint, prefix in (
        ("list_node_types", "automations:node-types"),
        ("list_trigger_types", "automations:trigger-types"),
        ("list_expression_functions", "automations:expression-functions"),
    ):
        assert f'@cached(ttl=300, prefix="{prefix}")' in source, endpoint
    # Above `@Shield.need`, so the permission is checked on a cache hit too.
    assert source.index("@cached(") > source.index("@Shield.need(")


@pytest.mark.asyncio
async def test_save_draft_rejects_malformed_expression_before_persisting() -> None:
    service = AutomationService()
    resource = _automation(owner_id=1)
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = resource
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    service.AutomationVersionRepository = AsyncMock()

    value, error = await service.save_draft(
        1,
        resource.uid,
        {
            "schema_version": SCHEMA_VERSION,
            "nodes": [{"config": {"url": {"$expression": "{{ $data."}}}],
        },
    )

    assert value is None
    assert isinstance(error, DraftInvalidError)
    service.AutomationVersionRepository.list_for_automation.assert_not_awaited()


@pytest.mark.asyncio
async def test_automation_service_enforces_ownership() -> None:
    service = AutomationService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = _automation(owner_id=2)
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    automation_id = uuid4()

    value, error = await service.get_owned(1, automation_id)

    assert value is None
    assert isinstance(error, AutomationForbiddenError)


@pytest.mark.asyncio
async def test_automation_service_returns_owned_resource() -> None:
    service = AutomationService()
    resource = _automation(owner_id=1)
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = resource
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None

    value, error = await service.get_owned(1, resource.uid)

    assert error is None
    assert value == resource


@pytest.mark.asyncio
async def test_automation_service_publishes_immutable_snapshot() -> None:
    service = AutomationService()
    resource = _automation(owner_id=1)
    draft = _version()
    published = _version(state="published")
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = resource
    service.AutomationRepository.attach_version.return_value = resource.model_copy(
        update={"status": AutomationStatus.PUBLISHED, "published_version_id": 2}
    )
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = [draft]
    service.AutomationVersionRepository.create.return_value = published

    value, error = await service.publish(1, resource.uid)

    assert error is None
    assert value is not None
    create_call = service.AutomationVersionRepository.create.await_args.args[0]
    assert create_call.state == "published"
    assert service.AutomationRepository.attach_version.await_args.args[2] == "published"


@pytest.mark.asyncio
async def test_publish_rejects_a_legacy_draft_with_malformed_expression() -> None:
    service = AutomationService()
    resource = _automation(owner_id=1)
    draft = _version()
    draft = draft.model_copy(
        update={
            "definition_json": {
                "schema_version": SCHEMA_VERSION,
                "nodes": [{"config": {"url": {"$expression": "{{ $data."}}}],
            }
        }
    )
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = resource
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    service.AutomationVersionRepository = AsyncMock()
    service.AutomationVersionRepository.list_for_automation.return_value = [draft]

    value, error = await service.publish(1, resource.uid)

    assert value is None
    assert isinstance(error, DraftInvalidError)
    service.AutomationVersionRepository.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_execution_service_requires_live_enabled() -> None:
    service = ExecutionService()
    resource = _automation(owner_id=1)
    resource = resource.model_copy(update={"published_version_id": 2})
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = resource
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None

    value, error = await service.create_for_owned(
        1, resource.uid, "live", "manual", "manual"
    )

    assert value is None
    assert isinstance(error, LiveNotEnabledError)


def _live_automation(**overrides: object) -> AutomationRead:
    base = {
        "published_version_id": 20,
        "draft_version_id": 21,
        "is_live_enabled": True,
    }
    return _automation(owner_id=1).model_copy(update={**base, **overrides})


def _execution_service_for(automation: AutomationRead) -> ExecutionService:
    service = ExecutionService()
    service.AutomationRepository = AsyncMock()
    service.AutomationRepository.get_by_uid.return_value = automation
    service.AutomationMemberRepository = AsyncMock()
    service.AutomationMemberRepository.get_level.return_value = None
    service.AutomationVersionRepository = AsyncMock()
    service.ExecutionRepository = AsyncMock()
    service.ExecutionRepository.create.side_effect = lambda payload: AutomationExecutionRead(
        uid=uuid4(),
        id=99,
        automation_id=payload.automation_id,
        automation_version_id=payload.automation_version_id,
        mode=payload.mode,
        trigger_id=payload.trigger_id,
        trigger_type=payload.trigger_type,
        event_id=payload.event_id,
        dedupe_key=payload.dedupe_key,
        status="queued",
        error_type=None,
        error_message=None,
        started_at=None,
        finished_at=None,
        lock_expires_at=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    return service


@pytest.mark.asyncio
async def test_live_execution_uses_published_version_never_the_draft() -> None:
    service = _execution_service_for(_live_automation())
    service.AutomationVersionRepository.get_by_id.return_value = _version(state="published")

    value, error = await service.create_for_owned(
        1, uuid4(), "live", "cron", "cron", "evt-1"
    )

    assert error is None
    assert value is not None
    assert value.automation_version_id == 20
    service.AutomationVersionRepository.get_by_id.assert_awaited_once_with(20)


@pytest.mark.asyncio
async def test_live_execution_rejects_a_draft_version() -> None:
    service = _execution_service_for(_live_automation())
    service.AutomationVersionRepository.get_by_id.return_value = _version(state="draft")

    value, error = await service.create_for_owned(1, uuid4(), "live", "cron", "cron")

    assert value is None
    assert isinstance(error, LiveNotEnabledError)
    service.ExecutionRepository.create.assert_not_called()


@pytest.mark.asyncio
async def test_test_execution_uses_the_draft_version() -> None:
    service = _execution_service_for(_live_automation())

    value, error = await service.create_for_owned(1, uuid4(), "test", "manual", "manual")

    assert error is None
    assert value is not None
    assert value.automation_version_id == 21
    service.AutomationVersionRepository.get_by_id.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("trigger_type", ["chat", "cron", "webhook"])
async def test_test_execution_rejects_external_triggers(trigger_type: str) -> None:
    service = _execution_service_for(_live_automation())

    value, error = await service.create_for_owned(1, uuid4(), "test", trigger_type, trigger_type)

    assert value is None
    assert isinstance(error, ExternalTriggerInTestError)
    service.ExecutionRepository.create.assert_not_called()


@pytest.mark.asyncio
async def test_template_service_reports_missing_owned_resource() -> None:
    service = TemplateService()
    service.TemplateRepository = AsyncMock()
    service.TemplateRepository.get_owned.return_value = None

    value, error = await service.delete_owned(1, uuid4())

    assert value is None
    assert isinstance(error, TemplateNotFoundError)


@pytest.mark.asyncio
async def test_template_create_redacts_credentials_before_persisting() -> None:
    service = TemplateService()
    service.TemplateRepository = AsyncMock()
    service.TemplateRepository.create.side_effect = lambda payload: payload

    value, error = await service.create(
        AutomationTemplateCreate(
            owner_id=1,
            name="Telegram",
            node_type="telegram_send",
            configuration_json={
                "chat_id": "42",
                "token": "1234:secret",
                "headers": {"Authorization": "Bearer abc"},
                "secret_count": 2,
            },
        )
    )

    assert error is None
    assert value is not None
    stored = value.configuration_json
    assert stored == {
        "chat_id": "42",
        "token": "[redacted]",
        "headers": {"Authorization": "[redacted]"},
        "secret_count": 2,
    }


@pytest.mark.asyncio
async def test_template_update_redacts_credentials_before_persisting() -> None:
    service = TemplateService()
    service.TemplateRepository = AsyncMock()
    service.TemplateRepository.get_owned.return_value = _automation(owner_id=1)
    service.TemplateRepository.update.side_effect = lambda uid, changes: changes

    value, error = await service.update_owned(
        1,
        uuid4(),
        AutomationTemplateUpdate(configuration_json={"api_key": "abc", "url": "https://x"}),
    )

    assert error is None
    assert value is not None
    assert value["configuration_json"] == {"api_key": "[redacted]", "url": "https://x"}
