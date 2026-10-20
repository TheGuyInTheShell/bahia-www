"""Draft read, optimistic revision, node traces and the execution worker.

These are the paths the editor depends on: hydrating a saved graph, not losing a
concurrent write, reading the per-node trace, and a queued run that actually
reaches a final status.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.addons.automations.domain import exceptions as errors
from src.addons.automations.domain.types import NodeEnvelope, VersionState
from src.addons.automations.domain.schemas import (
    AutomationRead,
    AutomationStatus,
    AutomationVersionRead,
)
from src.addons.automations.runtime import registry
from src.addons.automations.tests.conftest import register_builtins
from src.addons.automations.runtime.dispatcher import (
    ExecutionDispatcher,
    MAX_ATTEMPTS,
    PoisonMessageError,
    PublishOutcome,
    QueueFullError,
    backoff_delay,
)
from src.addons.automations.runtime.handler import MAX_PAYLOAD_CHARS, run_execution, safe_payload
from src.addons.automations.runtime.queue import InMemoryExecutionQueue
from src.addons.automations.runtime.worker import ExecutionWorker
from src.addons.automations.runtime.walk import MAX_NODES


@pytest.fixture(autouse=True)
def _registries():
    registry.clear()
    register_builtins()
    yield
    registry.clear()


# ---------------------------------------------------------------------------
# Stubs
# ---------------------------------------------------------------------------


def automation_read(owner_id: int = 1, **changes: Any) -> AutomationRead:
    return AutomationRead(
        uid=uuid4(),
        id=1,
        owner_id=owner_id,
        name="demo",
        slug="demo",
        description=None,
        status=AutomationStatus.DRAFT,
        draft_version_id=1,
        published_version_id=None,
        is_live_enabled=False,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        **changes,
    )


def version(revision: int = 3, state: VersionState = "draft", **changes: Any) -> AutomationVersionRead:
    fields: dict[str, Any] = {
        "uid": uuid4(),
        "automation_id": 1,
        "revision": revision,
        "state": state,
        "definition_json": {"schema_version": 1, "nodes": [], "edges": []},
        "editor_state_json": {"viewport": {"x": 0, "y": 0, "zoom": 1}},
        "checksum": "c" * 64,
        "created_by": 1,
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "published_at": None,
    }
    return AutomationVersionRead(**{**fields, **changes})


def execution_read(automation_id: int = 1, **changes: Any) -> Any:
    from src.addons.automations.domain.schemas import AutomationExecutionRead

    return AutomationExecutionRead(
        uid=uuid4(),
        id=7,
        automation_id=automation_id,
        automation_version_id=1,
        mode="test",
        trigger_id="manual-ui",
        trigger_type="manual",
        event_id="evt-1",
        dedupe_key="dedupe-1",
        status="queued",
        error_type=None,
        error_message=None,
        started_at=None,
        finished_at=None,
        lock_expires_at=None,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        **changes,
    )


class ServiceStub:
    """Minimal `AutomationService` surface: repositories are mocked, logic is real."""

    def __init__(self) -> None:
        from src.addons.automations.domain.services import AutomationService

        self._service = AutomationService()
        self.AutomationRepository = AsyncMock()
        self.AutomationVersionRepository = AsyncMock()
        self.AutomationMemberRepository = AsyncMock()
        self.AutomationMemberRepository.get_level.return_value = None
        self._service.AutomationRepository = self.AutomationRepository
        self._service.AutomationVersionRepository = self.AutomationVersionRepository
        self._service.AutomationMemberRepository = self.AutomationMemberRepository

    def __getattr__(self, name: str) -> Any:
        return getattr(self._service, name)


class ExecutionServiceStub:
    def __init__(self) -> None:
        from src.addons.automations.domain.services import ExecutionService

        self._service = ExecutionService()
        self.AutomationRepository = AsyncMock()
        self.AutomationMemberRepository = AsyncMock()
        self.AutomationMemberRepository.get_level.return_value = None
        self.ExecutionRepository = AsyncMock()
        self.NodeExecutionRepository = AsyncMock()
        for name, value in vars(self).items():
            if hasattr(value, "return_value"):
                setattr(self._service, name, value)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._service, name)


# ---------------------------------------------------------------------------
# T122 / T123 / FR-010 — reading the draft
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_draft_returns_definition_and_revision() -> None:
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = [
        version(5, "published"),
        version(3, "draft"),
    ]

    result, error = await service.get_draft(1, uuid4())

    assert error is None
    assert result is not None
    assert result.revision == 3
    assert result.definition == {"schema_version": 1, "nodes": [], "edges": []}
    assert result.editor_state == {"viewport": {"x": 0, "y": 0, "zoom": 1}}


@pytest.mark.asyncio
async def test_get_draft_is_404_when_nothing_is_saved() -> None:
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = []

    result, error = await service.get_draft(1, uuid4())

    assert result is None
    assert isinstance(error, errors.DraftNotFoundError)
    assert error.code == "draft_not_found"
    assert error.status_code == 404


@pytest.mark.asyncio
async def test_get_draft_is_403_without_the_read_capability() -> None:
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read(owner_id=2)
    service.AutomationVersionRepository.list_for_automation.return_value = [version()]

    result, error = await service.get_draft(1, uuid4())

    assert result is None
    assert isinstance(error, errors.AutomationForbiddenError)
    service.AutomationVersionRepository.list_for_automation.assert_not_called()


@pytest.mark.asyncio
async def test_a_low_level_member_can_read_the_draft() -> None:
    """A `viewer` and a `runner` read the draft; writing still needs `update`."""
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read(owner_id=2)
    service.AutomationMemberRepository.get_level.return_value = "viewer"
    service.AutomationVersionRepository.list_for_automation.return_value = [version()]

    result, error = await service.get_draft(1, uuid4())

    assert error is None
    assert result is not None

    write, write_error = await service.save_draft(
        1, uuid4(), {"schema_version": 1, "nodes": [], "edges": []}
    )
    assert write is None
    assert isinstance(write_error, errors.AutomationForbiddenError)


@pytest.mark.asyncio
async def test_get_draft_is_404_for_an_unknown_automation() -> None:
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = None

    result, error = await service.get_draft(1, uuid4())

    assert result is None
    assert isinstance(error, errors.AutomationNotFoundError)


# ---------------------------------------------------------------------------
# T127 / FR-029 — optimistic revision
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stale_revision_conflicts_without_overwriting() -> None:
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = [version(4)]
    service.AutomationVersionRepository.update_draft.return_value = version(4)

    result, error = await service.save_draft(
        1,
        uuid4(),
        {"schema_version": 1, "nodes": [], "edges": []},
        expected_revision=3,
    )

    assert result is None
    assert isinstance(error, errors.DraftRevisionConflictError)
    assert error.code == "draft_revision_conflict"
    assert error.status_code == 409
    assert error.current_revision == 4
    service.AutomationVersionRepository.update_draft.assert_not_called()


@pytest.mark.asyncio
async def test_a_matching_revision_saves() -> None:
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = [version(4)]
    service.AutomationVersionRepository.update_draft.return_value = version(4)
    service.AutomationRepository.attach_version.return_value = automation_read()

    result, error = await service.save_draft(
        1, uuid4(), {"schema_version": 1, "nodes": [], "edges": []}, expected_revision=4
    )

    assert error is None
    assert result is not None
    service.AutomationVersionRepository.update_draft.assert_awaited_once()


@pytest.mark.asyncio
async def test_saving_without_a_revision_keeps_working() -> None:
    """Callers that do not opt in to optimistic concurrency are unaffected."""
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = [version(9)]
    service.AutomationVersionRepository.update_draft.return_value = version(9)
    service.AutomationRepository.attach_version.return_value = automation_read()

    result, error = await service.save_draft(
        1, uuid4(), {"schema_version": 1, "nodes": [], "edges": []}
    )

    assert error is None
    service.AutomationVersionRepository.update_draft.assert_awaited_once()


# ---------------------------------------------------------------------------
# The first save of a new automation
# ---------------------------------------------------------------------------


def test_expected_revision_zero_is_accepted() -> None:
    """`0` is the legitimate encoding of "I expect no draft yet".

    Rejecting it made the first save of every new automation fail with a 422,
    which is the same silent "looks fine, does nothing" class this bundle
    exists to close.
    """
    from pydantic import ValidationError

    from src.addons.automations.presentation.api.types import SaveDraftRequest

    payload = SaveDraftRequest(
        definition={"schema_version": 1, "nodes": [], "edges": []},
        expected_revision=0,
    )
    assert payload.expected_revision == 0

    with pytest.raises(ValidationError):
        SaveDraftRequest(
            definition={"schema_version": 1, "nodes": [], "edges": []},
            expected_revision=-1,
        )


@pytest.mark.asyncio
async def test_the_first_save_creates_a_draft_and_returns_revision_one() -> None:
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = []
    service.AutomationVersionRepository.create.side_effect = lambda payload: version(
        payload.revision
    )
    service.AutomationRepository.attach_version.return_value = automation_read()

    result, error = await service.save_draft(
        1, uuid4(), {"schema_version": 1, "nodes": [], "edges": []}, expected_revision=0
    )

    assert error is None
    assert result is not None
    assert result.draft_revision == 1
    created = service.AutomationVersionRepository.create.await_args.args[0]
    assert created.revision == 1


@pytest.mark.asyncio
async def test_a_second_save_on_a_new_automation_is_not_a_conflict() -> None:
    """The client adopts the revision from the save response, so its own next
    edit must not collide with itself."""
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = [version(1)]
    service.AutomationVersionRepository.update_draft.return_value = version(1)
    service.AutomationRepository.attach_version.return_value = automation_read()

    result, error = await service.save_draft(
        1, uuid4(), {"schema_version": 1, "nodes": [], "edges": []}, expected_revision=1
    )

    assert error is None
    assert result is not None
    assert result.draft_revision == 1


@pytest.mark.asyncio
async def test_revision_zero_against_an_existing_draft_is_a_conflict() -> None:
    """A second tab that still believes there is no draft must be told so."""
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = [version(4)]

    result, error = await service.save_draft(
        1, uuid4(), {"schema_version": 1, "nodes": [], "edges": []}, expected_revision=0
    )

    assert result is None
    assert isinstance(error, errors.DraftRevisionConflictError)
    assert error.current_revision == 4
    service.AutomationVersionRepository.update_draft.assert_not_called()


@pytest.mark.asyncio
async def test_an_update_keeps_and_reports_the_same_revision() -> None:
    """`update_draft` does not bump the revision, so the client's copy stays valid."""
    service = ServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.AutomationVersionRepository.list_for_automation.return_value = [version(7)]
    service.AutomationVersionRepository.update_draft.return_value = version(7)
    service.AutomationRepository.attach_version.return_value = automation_read()

    result, error = await service.save_draft(
        1, uuid4(), {"schema_version": 1, "nodes": [], "edges": []}, expected_revision=7
    )

    assert error is None
    assert result is not None
    assert result.draft_revision == 7


def test_the_draft_revision_is_absent_from_other_responses() -> None:
    """It is populated only by the save path, so reads must leave it null."""
    payload = automation_read().model_dump()

    assert payload["draft_revision"] is None


# ---------------------------------------------------------------------------
# T160 / T161 / FR-021 — node traces
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_nodes_returns_the_trace() -> None:
    service = ExecutionServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.ExecutionRepository.get_by_uid.return_value = execution_read()
    service.NodeExecutionRepository.list_for_execution.return_value = ["trace-a", "trace-b"]

    result, error = await service.list_nodes(1, uuid4(), uuid4(), 50, 900)

    assert error is None
    assert result == ["trace-a", "trace-b"]
    service.NodeExecutionRepository.list_for_execution.assert_awaited_once_with(7, 50, 900)


@pytest.mark.asyncio
async def test_list_nodes_is_403_for_another_automation() -> None:
    """Without the membership check the URL would read across automations."""
    service = ExecutionServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.ExecutionRepository.get_by_uid.return_value = execution_read(automation_id=99)

    result, error = await service.list_nodes(1, uuid4(), uuid4())

    assert result is None
    assert isinstance(error, errors.ExecutionNodesForbiddenError)
    assert error.code == "execution_nodes_forbidden"
    service.NodeExecutionRepository.list_for_execution.assert_not_called()


@pytest.mark.asyncio
async def test_list_nodes_is_404_without_the_read_capability() -> None:
    service = ExecutionServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read(owner_id=2)

    result, error = await service.list_nodes(1, uuid4(), uuid4())

    assert result is None
    assert isinstance(error, errors.AutomationForbiddenError)


@pytest.mark.asyncio
async def test_list_nodes_is_404_for_an_unknown_execution() -> None:
    service = ExecutionServiceStub()
    service.AutomationRepository.get_by_uid.return_value = automation_read()
    service.ExecutionRepository.get_by_uid.return_value = None

    result, error = await service.list_nodes(1, uuid4(), uuid4())

    assert result is None
    assert isinstance(error, errors.ExecutionNotFoundError)


@pytest.mark.asyncio
async def test_list_for_owned_pushes_the_filters_to_the_repository() -> None:
    """FR-031: filters and the keyset are a server contract, not a client filter."""
    service = ExecutionServiceStub()
    service.AutomationRepository.get_owned.return_value = automation_read()
    service.ExecutionRepository.list_for_automation.return_value = []
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)

    result, error = await service.list_for_owned(
        1,
        uuid4(),
        25,
        mode="test",
        status="failed",
        error_type="node",
        created_after=since,
        before_id=900,
    )

    assert error is None
    assert result == []
    service.ExecutionRepository.list_for_automation.assert_awaited_once_with(
        1,
        25,
        mode="test",
        status="failed",
        error_type="node",
        created_after=since,
        before_id=900,
    )


def test_the_execution_dto_carries_the_pagination_cursor() -> None:
    """`id` stays excluded; the cursor is a separate, explicit token."""
    payload = execution_read().model_dump()

    assert "id" not in payload
    assert "cursor_id" in payload
    # The repository is what fills it, so the value is None on a bare DTO.
    assert payload["cursor_id"] is None


def test_the_repository_exposes_the_cursor() -> None:
    """`ExecutionRepository._to_schema` is where the keyset comes from."""
    from datetime import datetime as dt

    from src.addons.automations.domain.models import AutomationExecution
    from src.addons.automations.domain.repository import ExecutionRepository

    row = AutomationExecution(
        id=42,
        automation_id=1,
        automation_version_id=1,
        mode="test",
        trigger_id="manual-ui",
        trigger_type="manual",
        status="queued",
    )
    row.uid = str(uuid4())
    row.created_at = dt(2026, 1, 1, tzinfo=timezone.utc)
    row.updated_at = dt(2026, 1, 1, tzinfo=timezone.utc)

    schema = ExecutionRepository()._to_schema(row)

    assert schema.cursor_id == 42
    assert schema.model_dump()["cursor_id"] == 42
    assert "id" not in schema.model_dump()


# ---------------------------------------------------------------------------
# T169 / T170 / FR-030, FR-032 — dispatcher
# ---------------------------------------------------------------------------


class RecordingPublisher:
    def __init__(self, *, fail: bool = False, fail_times: int | None = None) -> None:
        self.published: list[Any] = []
        self.fail = fail
        self.fail_times = fail_times
        self.calls = 0

    def publish(self, execution_id: Any) -> None:
        self.calls += 1
        if self.fail_times is not None and self.calls <= self.fail_times:
            raise RuntimeError("transport_down")
        if self.fail:
            raise RuntimeError("transport_down")
        self.published.append(execution_id)

    def depth(self) -> int:
        return len(self.published)


def test_publish_reports_failure_without_raising() -> None:
    """A lost publish delays the run; the recovery pass reclaims it."""
    dispatcher = ExecutionDispatcher(RecordingPublisher(fail=True))
    outcome = dispatcher.publish(uuid4())

    assert outcome == PublishOutcome(False, "RuntimeError")
    assert dispatcher.metrics.publish_failures == 1


def test_recovery_reclaims_a_committed_row_whose_publish_failed() -> None:
    """The exact FR-030 case: the commit landed, the first publish did not."""
    publisher = RecordingPublisher(fail_times=1)
    dispatcher = ExecutionDispatcher(publisher)
    execution_id = uuid4()

    assert dispatcher.publish(execution_id).published is False
    recovered = dispatcher.recover_queued([execution_id])

    assert recovered == [execution_id]
    assert publisher.published == [execution_id]
    assert dispatcher.metrics.recovered == 1


def test_recovery_stops_after_the_attempt_ceiling() -> None:
    """A publish that never lands must stop, not spin forever in the recovery loop."""
    publisher = RecordingPublisher(fail=True)
    dispatcher = ExecutionDispatcher(publisher)
    execution_id = uuid4()

    for _ in range(MAX_ATTEMPTS):
        assert dispatcher.recover_queued([execution_id]) == []
    assert dispatcher.recover_queued([execution_id]) == []

    assert execution_id in dispatcher.dead_letter
    assert dispatcher.dead_letter[execution_id] == "max_attempts_exceeded"
    assert publisher.calls == MAX_ATTEMPTS


def test_backoff_grows_and_is_bounded() -> None:
    first = [backoff_delay(1, jitter=False) for _ in range(3)]
    later = [backoff_delay(6, jitter=False) for _ in range(3)]

    assert first == [0.5, 0.5, 0.5]
    assert later == [16.0, 16.0, 16.0]
    assert backoff_delay(99, jitter=False) == 30.0


def test_backoff_jitter_spreads_the_retries() -> None:
    samples = {backoff_delay(6) for _ in range(20)}

    assert len(samples) > 1
    assert all(0 <= value <= 30.0 for value in samples)


def test_backpressure_drops_instead_of_growing_without_bound() -> None:
    from src.addons.automations.runtime.dispatcher import MAX_QUEUE_DEPTH

    class FullQueue:
        def publish(self, execution_id: Any) -> None:
            raise QueueFullError("full")

        def depth(self) -> int:
            return MAX_QUEUE_DEPTH

    dispatcher = ExecutionDispatcher(FullQueue())
    outcome = dispatcher.publish(uuid4())

    assert outcome.published is False
    assert outcome.reason == "queue_full"
    assert dispatcher.metrics.dropped_over_capacity == 1


def test_a_poison_message_goes_straight_to_dead_letter() -> None:
    dispatcher = ExecutionDispatcher(RecordingPublisher())
    execution_id = uuid4()

    retry = dispatcher.register_failure(execution_id, PoisonMessageError("bad payload"))

    assert retry is False
    assert dispatcher.dead_letter[execution_id] == "bad payload"


def test_a_transient_failure_is_retried_up_to_the_ceiling() -> None:
    dispatcher = ExecutionDispatcher(RecordingPublisher())
    execution_id = uuid4()

    outcomes = [
        dispatcher.register_failure(execution_id, RuntimeError("boom"))
        for _ in range(MAX_ATTEMPTS)
    ]

    assert outcomes[:-1] == [True] * (MAX_ATTEMPTS - 1)
    assert outcomes[-1] is False


def test_queue_age_is_reported_for_the_status_bar() -> None:
    dispatcher = ExecutionDispatcher(RecordingPublisher())
    dispatcher.publish(uuid4())

    assert dispatcher.observe_queue_age() >= 0.0


# ---------------------------------------------------------------------------
# T168 / FR-023, FR-025 — the worker handler
# ---------------------------------------------------------------------------


class StoreStub:
    def __init__(self, definition: dict[str, Any] | None) -> None:
        self.definition = definition
        self.traces: list[Any] = []
        self.closed: tuple[Any, ...] | None = None
        self.running = False
        self.cancelled = False

    async def load_version(self, version_id: int) -> Any:
        if self.definition is None:
            return None
        return version(1, definition_json=self.definition)

    async def load_envelope(self, event_key: str) -> NodeEnvelope:
        return NodeEnvelope(data=[{"amount": 250}], error=None)

    async def mark_running(self, execution_id: int) -> None:
        self.running = True

    async def is_cancelled(self, execution_id: int) -> bool:
        return self.cancelled

    async def save_trace(self, execution_id: int, payload: Any) -> None:
        self.traces.append(payload)

    async def close(
        self, execution_id: int, status: str, error_type: str | None,
        error_message: str | None, started_at: datetime, finished_at: datetime,
    ) -> None:
        self.closed = (status, error_type, error_message)


def _flow() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "end", "type": "finish", "version": 1, "config": {}},
        ],
        "edges": [{"source": "t", "target": "end", "source_port": "output", "target_port": "input"}],
    }


@pytest.mark.asyncio
async def test_a_queued_run_ends_completed_with_a_trace_per_node() -> None:
    store = StoreStub(_flow())

    outcome = await run_execution(uuid4(), 7, 1, "manual-ui", "test", cast(Any, store))

    assert outcome.status == "completed"
    assert store.running is True
    assert store.closed is not None and store.closed[0] == "completed"
    assert [trace.node_id for trace in store.traces] == ["end"]
    assert store.traces[0].status == "completed"
    assert store.traces[0].started_at is not None
    assert store.traces[0].finished_at is not None


@pytest.mark.asyncio
async def test_a_handled_error_branch_ends_completed_with_errors() -> None:
    """A branch that reaches Finish is not a failure: the two states are distinct."""
    from src.addons.automations.runtime.contracts import NodeContext, NodeResult
    from src.addons.automations.runtime.registry import NodeDefinition, register_node

    class Boom:
        async def execute(self, context: NodeContext, envelope: NodeEnvelope) -> NodeResult:
            return NodeResult(
                envelope=NodeEnvelope(data=[], error="synthetic failure"),
                selected_ports=["error"],
                error_type="node",
                handled=True,
            )

    register_node(
        "http_request",
        Boom(),
        NodeDefinition(type="http_request", version=1, label="HTTP", category="integration"),
        replace=True,
    )
    flow = {
        "schema_version": 1,
        "nodes": [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "call", "type": "http_request", "version": 1, "config": {}},
            {"id": "end", "type": "finish", "version": 1, "config": {}},
        ],
        "edges": [
            {"source": "t", "target": "call", "source_port": "output", "target_port": "input"},
            {"source": "call", "target": "end", "source_port": "error", "target_port": "input"},
        ],
    }
    store = StoreStub(flow)

    outcome = await run_execution(uuid4(), 7, 1, "manual-ui", "test", cast(Any, store))

    assert outcome.status == "completed_with_errors"
    assert store.closed is not None
    assert store.closed[0] == "completed_with_errors"
    assert store.closed[0] != "failed"
    # The port is persisted, not inferred: it is the only record of which rule
    # or branch fired, and the editor used to guess it out of the payload. The
    # `finish` that closed the branch selected nothing, and that is recorded too.
    assert [trace.selected_ports for trace in store.traces] == [["error"], []]


@pytest.mark.asyncio
async def test_an_unhandled_error_ends_failed() -> None:
    from src.addons.automations.runtime.contracts import NodeContext, NodeResult
    from src.addons.automations.runtime.registry import NodeDefinition, register_node

    class Boom:
        async def execute(self, context: NodeContext, envelope: NodeEnvelope) -> NodeResult:
            return NodeResult(
                envelope=NodeEnvelope(data=[], error="upstream exploded"),
                selected_ports=[],
                error_type="node",
                handled=False,
            )

    register_node(
        "http_request",
        Boom(),
        NodeDefinition(
            type="http_request", version=1, label="HTTP", category="integration",
            allow_error_output=False,
        ),
        replace=True,
    )
    flow = {
        "schema_version": 1,
        "nodes": [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "call", "type": "http_request", "version": 1, "config": {}},
        ],
        "edges": [{"source": "t", "target": "call", "source_port": "output", "target_port": "input"}],
    }
    store = StoreStub(flow)

    outcome = await run_execution(uuid4(), 7, 1, "manual-ui", "test", cast(Any, store))

    assert outcome.status == "failed"
    assert store.closed is not None and store.closed[0] == "failed"


@pytest.mark.asyncio
async def test_an_error_port_nobody_listens_to_fails_the_run() -> None:
    """The error existed, nothing was wired to it, and the run called it handled.

    `error_result` asked whether the port *exists* rather than whether anything
    is connected to it, so the node selected `error`, the queue received
    nothing, and the walk drained and returned `completed_with_errors` — a real
    failure reported as a success. This is the case neither of the two tests
    above covers: those wire `error` to `finish`, and switch
    `allow_error_output` off instead.
    """
    register_builtins()
    flow = {
        "schema_version": 1,
        "nodes": [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {
                "id": "call",
                "type": "http_request",
                "version": 1,
                # A scheme `httpx` rejects before any socket opens: the failure
                # is real, deterministic and offline.
                "config": {"url": "notaurl"},
            },
            {"id": "end", "type": "finish", "version": 1, "config": {}},
        ],
        "edges": [
            {"source": "t", "target": "call", "source_port": "output", "target_port": "input"},
            {"source": "call", "target": "end", "source_port": "output", "target_port": "input"},
            # No edge leaves `call` on `error`.
        ],
    }
    store = StoreStub(flow)

    outcome = await run_execution(uuid4(), 7, 1, "manual-ui", "test", cast(Any, store))

    assert outcome.status == "failed", (
        "an error with nowhere to go is a failure, not a handled error"
    )
    assert store.closed is not None and store.closed[0] == "failed"


@pytest.mark.asyncio
async def test_a_missing_version_fails_the_run() -> None:
    store = StoreStub(None)

    outcome = await run_execution(uuid4(), 7, 1, "manual-ui", "test", cast(Any, store))

    assert outcome.status == "failed"
    assert store.traces == []


@pytest.mark.asyncio
async def test_a_cancelled_run_stops_between_nodes() -> None:
    flow = {
        "schema_version": 1,
        "nodes": [
            {"id": "t", "type": "manual", "version": 1, "config": {}, "is_trigger": True},
            {"id": "a", "type": "finish", "version": 1, "config": {}},
        ],
        "edges": [{"source": "t", "target": "a", "source_port": "output", "target_port": "input"}],
    }
    store = StoreStub(flow)
    store.cancelled = True

    outcome = await run_execution(uuid4(), 7, 1, "manual-ui", "test", cast(Any, store))

    assert outcome.status == "cancelled"
    assert store.closed is not None and store.closed[0] == "cancelled"


def test_traces_are_redacted_before_they_are_persisted() -> None:
    envelope = NodeEnvelope(
        data=[{"token": "super-secret", "api_key": "k", "amount": 10}], error=None
    )

    payload = safe_payload(envelope)

    assert payload["data"] == [{"token": "[redacted]", "api_key": "[redacted]", "amount": 10}]


def test_oversized_traces_are_truncated() -> None:
    envelope = NodeEnvelope(data=[{"blob": "x" * (MAX_PAYLOAD_CHARS * 2)}], error=None)

    payload = safe_payload(envelope)

    assert payload["truncated"] is True
    assert payload["data"] == []
    assert str(payload["preview"]).endswith("...[truncated]")


def test_the_node_limit_is_the_one_the_ui_warns_about() -> None:
    """FR-033: the UI must not build a graph the runtime will reject."""
    from src.addons.automations.runtime.walk import MAX_NODES as WALK_LIMIT

    assert WALK_LIMIT == MAX_NODES == 100


# ---------------------------------------------------------------------------
# T168 — the worker loop
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_worker_runs_a_queued_execution_to_the_end() -> None:
    queue = InMemoryExecutionQueue()
    worker = ExecutionWorker(queue, lambda uid: asyncio.sleep(0))
    execution_id = uuid4()
    await queue.enqueue(execution_id)

    assert await worker.run_once() == execution_id
    assert queue.inflight == 0


@pytest.mark.asyncio
async def test_the_worker_requeues_a_transient_failure() -> None:
    queue = InMemoryExecutionQueue()
    dispatcher = ExecutionDispatcher(_NeverFails())
    attempts: list[Any] = []

    async def handler(uid: Any) -> None:
        attempts.append(uid)
        raise RuntimeError("transient")

    worker = ExecutionWorker(queue, handler, dispatcher=dispatcher)
    execution_id = uuid4()
    await queue.enqueue(execution_id)

    await worker.run_once()

    assert attempts == [execution_id]
    assert dispatcher.attempts[execution_id] == 1
    # Requeued with the dispatcher's backoff, so it sits on a timer rather than
    # in the queue: still owned, not lost, and not in flight.
    assert queue.inflight == 0
    assert dispatcher.next_delay(execution_id) >= 0.0


@pytest.mark.asyncio
async def test_the_worker_acknowledges_a_poison_message() -> None:
    queue = InMemoryExecutionQueue()
    dispatcher = ExecutionDispatcher(_NeverFails())
    execution_id = uuid4()

    async def handler(uid: Any) -> None:
        raise PoisonMessageError("unparseable payload")

    worker = ExecutionWorker(queue, handler, dispatcher=dispatcher)
    await queue.enqueue(execution_id)

    await worker.run_once()

    assert queue.inflight == 0
    assert execution_id in dispatcher.dead_letter


@pytest.mark.asyncio
async def test_the_worker_stops_on_shutdown_and_closes_the_queue() -> None:
    queue = InMemoryExecutionQueue()
    worker = ExecutionWorker(queue, lambda uid: asyncio.sleep(0))
    await worker.start()
    assert worker.running is True

    await worker.stop()

    assert worker.running is False
    assert await worker.run_once() is None


class _NeverFails:
    def publish(self, execution_id: Any) -> None: ...

    def depth(self) -> int:
        return 0


# ---------------------------------------------------------------------------
# FR-024 — the enqueue happens after the commit
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_test_endpoint_publishes_only_after_the_commit(monkeypatch: Any) -> None:
    """A run enqueued before the commit could execute a transaction that rolls back."""
    from types import SimpleNamespace

    from src.addons.automations.presentation.api.controller import AutomationsController
    import src.addons.automations.presentation.api.controller as module

    order: list[str] = []
    controller = _controller_stub()

    async def commit() -> None:
        order.append("commit")

    db = SimpleNamespace(commit=commit)
    monkeypatch.setattr(module, "publish_execution", lambda uid: order.append("publish"))

    await controller.run_test(cast_request(), uuid4(), _payload(), db)

    assert order == ["commit", "publish"]


@pytest.mark.asyncio
async def test_a_failed_commit_never_publishes(monkeypatch: Any) -> None:
    from types import SimpleNamespace

    from src.addons.automations.presentation.api.controller import AutomationsController
    import src.addons.automations.presentation.api.controller as module

    published: list[Any] = []
    controller = _controller_stub()

    async def failing_commit() -> None:
        raise RuntimeError("commit failed")

    db = SimpleNamespace(commit=failing_commit)
    monkeypatch.setattr(module, "publish_execution", published.append)

    with pytest.raises(RuntimeError):
        await controller.run_test(cast_request(), uuid4(), _payload(), db)

    assert published == []


def _controller_stub() -> Any:
    from types import SimpleNamespace

    from src.addons.automations.presentation.api.controller import AutomationsController

    controller = AutomationsController.__new__(AutomationsController)
    controller.UsersService = SimpleNamespace(
        get_current_user_api=lambda token, db: _await((SimpleNamespace(id=42), None))
    )
    controller.ExecutionService = SimpleNamespace(
        create_for_owned=lambda *args, **kwargs: _await((execution_read(), None))
    )
    return controller


def cast_request() -> Any:
    from unittest.mock import MagicMock

    request = MagicMock()
    request.cookies = {"access_token": "valid"}
    return request


def _payload() -> Any:
    from src.addons.automations.presentation.api.types import TestRunRequest

    return TestRunRequest(trigger_id="manual-ui", trigger_type="manual")


def _await(value: Any) -> Any:
    async def inner() -> Any:
        return value

    return inner()


def test_lease_is_long_enough_for_a_normal_run() -> None:
    from src.addons.automations.runtime.dispatcher import LEASE_SECONDS

    assert LEASE_SECONDS >= int(timedelta(minutes=2).total_seconds())
