"""Schemas del módulo de Actor."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ActorProfileWrite(BaseModel):
    """Definición contextual del Actor; los requisitos de entrada son del Workspace."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    knowledge_description: str = Field(min_length=1)


class ActorProfileUpdate(BaseModel):
    """Actualización parcial del Actor: solo cambia los campos enviados."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    knowledge_description: str | None = Field(default=None, min_length=1)


class ActorProfileRead(BaseModel):
    id: int
    workspace_id: int
    user_id: int
    title: str
    knowledge_description: str
    entry_requirements: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ActorSummary(BaseModel):
    """Actor visible para dirigir mensajes."""

    id: int
    workspace_id: int
    user_id: int
    title: str
