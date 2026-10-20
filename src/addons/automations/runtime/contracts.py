"""Contratos internos del runtime (spec 020, contracts/domain.md).

Los handlers reciben `NodeContext` y devuelven `NodeResult`. No conocen ORM
ni llaman a repositories. Las integraciones externas no deciden ownership,
idempotencia, límites ni estados de negocio.
"""

from __future__ import annotations

from typing import NotRequired, Protocol, TypedDict
from uuid import UUID

from src.addons.automations.domain.types import (
    ErrorType,
    ExecutionMode,
    JsonObject,
    NodeEnvelope,
)


class NodeContext(TypedDict):
    config: JsonObject
    mode: ExecutionMode
    automation_id: str
    version_id: str
    execution_id: str
    allowed_ports: list[str]
    owner_id: NotRequired[int]


class NodeResult(TypedDict):
    envelope: NodeEnvelope
    selected_ports: list[str]
    error_type: ErrorType | None
    handled: bool


class TriggerEnvelope(TypedDict):
    event_key: str
    envelope: NodeEnvelope


class PublishedVersion(TypedDict):
    automation_id: str
    version_id: str
    revision: int
    owner_id: NotRequired[int]
    config: NotRequired[JsonObject]
    node_id: NotRequired[str]


class NodeHandler(Protocol):
    async def execute(self, context: NodeContext, envelope: NodeEnvelope) -> NodeResult: ...


class TriggerAdapter(Protocol):
    async def normalize(
        self, event: JsonObject, config: JsonObject | None = None
    ) -> TriggerEnvelope: ...
    async def subscribe(self, version: PublishedVersion) -> None: ...
    async def unsubscribe(self, version: PublishedVersion) -> None: ...


class ExecutionQueue(Protocol):
    async def enqueue(self, execution_id: UUID) -> None: ...
    async def receive(self) -> UUID: ...
    async def acknowledge(self, execution_id: UUID) -> None: ...
    async def requeue(self, execution_id: UUID, delay: float) -> None: ...
    async def close(self) -> None: ...


__all__ = [
    "NodeContext",
    "NodeResult",
    "TriggerEnvelope",
    "PublishedVersion",
    "NodeHandler",
    "TriggerAdapter",
    "ExecutionQueue",
]
