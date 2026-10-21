"""Schemas del módulo de ChatSession."""

from datetime import datetime

from pydantic import BaseModel


class ChatSessionCreate(BaseModel):
    actor_profile_id: int | None = None
    kind: str = "user"


class ChatSessionRead(BaseModel):
    id: int
    workspace_id: int
    owner_user_id: int
    actor_profile_id: int | None = None
    kind: str
    status: str
    created_at: datetime | None = None
