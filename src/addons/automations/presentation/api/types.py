"""Modelos de request del API de automations.

El `owner_id` nunca se acepta desde el cliente: lo resuelve el controller con
la sesión autenticada.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import AccessLevel, TriggerType


class AutomationCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)
    description: str | None = None
    definition_json: dict[str, object] = Field(default_factory=dict)
    editor_state_json: dict[str, object] = Field(default_factory=dict)


class AutomationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)
    description: str | None = None


class SaveDraftRequest(BaseModel):
    definition: dict[str, object]
    editor_state: dict[str, object] | None = None
    # Optimistic concurrency: the revision the client hydrated.
    #
    # `0` is the legitimate encoding of "I expect no draft yet", which is what
    # a client that got a 404 holds. Rejecting it would make the first save of
    # every new automation fail with a 422. `None` keeps the unconditional
    # overwrite for callers that do not opt in.
    expected_revision: int | None = Field(default=None, ge=0)


class TestRunRequest(BaseModel):
    trigger_id: str = Field(min_length=1, max_length=64)
    trigger_type: TriggerType = "manual"
    event_id: str | None = Field(default=None, max_length=128)


class MemberGrantRequest(BaseModel):
    """El `automation_id` lo resuelve el controller desde el path."""

    user_id: int
    access_level: AccessLevel


class RollbackRequest(BaseModel):
    revision: int = Field(ge=1)


__all__ = [
    "AutomationCreateRequest",
    "AutomationUpdateRequest",
    "MemberGrantRequest",
    "RollbackRequest",
    "SaveDraftRequest",
    "TestRunRequest",
]
