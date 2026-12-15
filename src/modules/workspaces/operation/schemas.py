"""Schemas del módulo de Operation."""

from datetime import datetime

from pydantic import BaseModel


class OperationRead(BaseModel):
    id: int
    workspace_id: int | None = None
    actor_user_id: int
    actor_profile_id: int | None = None
    kind: str
    status: str
    request_hash: str
    result_ref: str | None = None
    failure_code: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    actor_title: str | None = None
    recipient_actor_title: str | None = None


class OperationDetail(OperationRead):
    content: str | None = None
    can_view_content: bool = False


class OperationPage(BaseModel):
    items: list[OperationRead]
    next_cursor: int | None = None
