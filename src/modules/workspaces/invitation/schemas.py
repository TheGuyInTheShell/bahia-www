"""Schemas del módulo de Invitation."""

from datetime import datetime

from pydantic import BaseModel

from ..actor.schemas import ActorProfileWrite

class InvitationCreate(BaseModel):
    expires_at: datetime


class InvitationRead(BaseModel):
    id: int
    workspace_id: int
    expires_at: datetime
    revoked_at: datetime | None = None
    redeemed_at: datetime | None = None
    created_by_user_id: int
    status: str


class InvitationCreated(InvitationRead):
    """El token plano se muestra una sola vez y nunca se vuelve a persistir."""

    token: str


class InvitationRedeem(ActorProfileWrite):
    token: str
