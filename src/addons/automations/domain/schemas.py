"""Schemas Pydantic del dominio automations (spec 020, Phase 2)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.addons.automations.domain.types import (
    AccessLevel,
    ErrorType,
    ExecutionMode,
    ExecutionStatus,
    NodeStatus,
    NodeType,
    TriggerType,
    VersionState,
)


class AutomationStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    DISABLED = "disabled"
    ARCHIVED = "archived"


class EventClaimStatus(str, Enum):
    CLAIMED = "claimed"
    ENQUEUED = "enqueued"
    RUNNING = "running"
    COMPLETED = "completed"
    RELEASED = "released"


class AutomationCreate(BaseModel):
    owner_id: int
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)
    description: str | None = None
    definition_json: dict[str, object] = Field(default_factory=dict)
    editor_state_json: dict[str, object] = Field(default_factory=dict)


class AutomationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)
    description: str | None = None
    is_live_enabled: bool | None = None


class AutomationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: UUID
    id: int = Field(exclude=True)
    owner_id: int
    name: str
    slug: str
    description: str | None
    status: AutomationStatus
    draft_version_id: int | None
    published_version_id: int | None
    is_live_enabled: bool
    # Revision of the draft version, populated **only** by the draft-save
    # response. The revision lives on the version row, not on the automation,
    # and `draft_version_id` is a row id, so this is the one place the editor
    # can learn which revision it just wrote — and therefore what to send as
    # `expected_revision` next. `None` everywhere else.
    draft_revision: int | None = None
    created_at: datetime
    updated_at: datetime


class AutomationVersionCreate(BaseModel):
    automation_id: int
    revision: int = Field(ge=1)
    state: VersionState = "draft"
    definition_json: dict[str, object]
    editor_state_json: dict[str, object] = Field(default_factory=dict)
    checksum: str = Field(min_length=1, max_length=64)
    created_by: int
    published_at: datetime | None = None


class AutomationVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: UUID
    automation_id: int
    revision: int
    state: VersionState
    definition_json: dict[str, object]
    editor_state_json: dict[str, object]
    checksum: str
    created_by: int
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None


class AutomationDraftRead(BaseModel):
    """What the editor hydrates from: the executable graph plus the visual state.

    `definition` holds the topology and the configuration; `editor_state` holds
    the viewport. Keeping them apart is what stops editor internals from leaking
    into the graph the runtime executes.
    """

    definition: dict[str, object]
    editor_state: dict[str, object] = Field(default_factory=dict)
    revision: int


class AutomationExecutionCreate(BaseModel):
    automation_id: int
    automation_version_id: int
    mode: ExecutionMode
    trigger_id: str = Field(min_length=1, max_length=64)
    trigger_type: TriggerType
    event_id: str | None = Field(default=None, max_length=128)
    dedupe_key: str | None = Field(default=None, max_length=256)
    status: ExecutionStatus = "queued"
    error_type: ErrorType | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    lock_expires_at: datetime | None = None


class AutomationExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: UUID
    id: int = Field(exclude=True)
    # Opaque keyset token for FR-031 pagination. `id` stays excluded so
    # controllers cannot reach for the primary key; this is a cursor, not one.
    cursor_id: int | None = None
    automation_id: int
    automation_version_id: int
    mode: ExecutionMode
    trigger_id: str
    trigger_type: TriggerType
    event_id: str | None
    dedupe_key: str | None
    status: ExecutionStatus
    error_type: ErrorType | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    lock_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


class NodeExecutionCreate(BaseModel):
    execution_id: int
    node_id: str = Field(min_length=1, max_length=64)
    node_type: NodeType
    status: NodeStatus = "pending"
    attempt: int = Field(default=0, ge=0)
    input_json: dict[str, object] = Field(default_factory=dict)
    output_json: dict[str, object] = Field(default_factory=dict)
    selected_ports: list[str] = Field(default_factory=list)
    error_type: ErrorType | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class NodeExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: UUID
    execution_id: int
    node_id: str
    node_type: NodeType
    status: NodeStatus
    attempt: int
    input_json: dict[str, object]
    output_json: dict[str, object]
    selected_ports: list[str]
    error_type: ErrorType | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AutomationEventClaimCreate(BaseModel):
    automation_id: int
    automation_version_id: int
    trigger_id: str = Field(min_length=1, max_length=64)
    event_key: str = Field(min_length=1, max_length=256)
    status: EventClaimStatus = EventClaimStatus.CLAIMED
    claimed_at: datetime | None = None
    expires_at: datetime | None = None
    execution_id: int | None = None


class AutomationEventClaimRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: UUID
    automation_id: int
    automation_version_id: int
    trigger_id: str
    event_key: str
    status: EventClaimStatus
    claimed_at: datetime | None
    expires_at: datetime | None
    execution_id: int | None
    created_at: datetime
    updated_at: datetime


class EventClaimResult(BaseModel):
    claim: AutomationEventClaimRead
    created: bool


class AutomationTemplateCreate(BaseModel):
    owner_id: int
    name: str = Field(min_length=1, max_length=120)
    node_type: NodeType
    configuration_json: dict[str, object] = Field(default_factory=dict)
    schema_version: int = Field(default=1, ge=1)


class AutomationTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    configuration_json: dict[str, object] | None = None
    schema_version: int | None = Field(default=None, ge=1)


class AutomationTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: UUID
    owner_id: int
    name: str
    node_type: NodeType
    configuration_json: dict[str, object]
    schema_version: int
    created_at: datetime
    updated_at: datetime


class ExecutionRecoveryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    execution_id: UUID
    status: ExecutionStatus
    mode: ExecutionMode
    updated_at: datetime
    lock_expires_at: datetime | None = None


class AutomationMemberCreate(BaseModel):
    automation_id: int
    user_id: int
    access_level: AccessLevel
    invited_by: int | None = None


class AutomationMemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uid: UUID
    id: int = Field(exclude=True)
    automation_id: int
    user_id: int
    access_level: AccessLevel
    invited_by: int | None
    created_at: datetime
    updated_at: datetime


__all__ = [
    "AutomationCreate",
    "AutomationDraftRead",
    "AutomationEventClaimCreate",
    "AutomationEventClaimRead",
    "AutomationExecutionCreate",
    "AutomationExecutionRead",
    "AutomationMemberCreate",
    "AutomationMemberRead",
    "AutomationRead",
    "AutomationStatus",
    "AutomationTemplateCreate",
    "AutomationTemplateRead",
    "AutomationTemplateUpdate",
    "AutomationUpdate",
    "AutomationVersionCreate",
    "AutomationVersionRead",
    "EventClaimResult",
    "EventClaimStatus",
    "ExecutionRecoveryRead",
    "NodeExecutionCreate",
    "NodeExecutionRead",
]
