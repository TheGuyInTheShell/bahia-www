"""Schemas del concepto CommandLog."""

from datetime import datetime

from pydantic import BaseModel


class CommandLogRead(BaseModel):
    id: int
    workspace_id: int | None = None
    user_id: int
    session_id: int | None = None
    actor_profile_id: int | None = None
    operation_id: int | None = None
    command: str | None = None
    argument: str | None = None
    source: str
    status: str
    confidence: float | None = None
    reason_codes: list[str]
    language: str | None = None
    created_at: datetime | None = None


class CommandLogPage(BaseModel):
    """Página del log de comandos."""

    items: list[CommandLogRead]
    total: int
    limit: int
    offset: int
