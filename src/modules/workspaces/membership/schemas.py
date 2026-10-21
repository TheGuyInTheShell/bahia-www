"""Schemas del módulo de Membership."""

from datetime import datetime

from pydantic import BaseModel


class MembershipRead(BaseModel):
    id: int
    workspace_id: int
    user_id: int
    capabilities: list[str]
    status: str
    joined_at: datetime | None = None


class MembershipWithUser(MembershipRead):
    username: str | None = None
    full_name: str | None = None


class MembershipState(BaseModel):
    """Estado de la participación del usuario autenticado."""

    workspace_id: int
    user_id: int
    capabilities: list[str]
    role: str
    status: str
    actor_profile_required: bool
    actor_profile: "ActorProfileRead | None" = None


class MembershipCapabilitiesUpdate(BaseModel):
    capabilities: list[str]


from ..actor.schemas import ActorProfileRead  # noqa: E402  (resolución de referencia)

MembershipState.model_rebuild()
