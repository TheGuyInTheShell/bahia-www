"""Schemas del módulo de Audit."""

from datetime import datetime

from pydantic import BaseModel


class AuditEventRead(BaseModel):
    id: int
    operation_id: int | None = None
    workspace_id: int | None = None
    session_id: int | None = None
    user_id: int
    actor_profile_id: int | None = None
    event_type: str
    resource_ref: str
    decision: str
    reason_codes: list[str]
    metadata_redacted: dict
    created_at: datetime | None = None
