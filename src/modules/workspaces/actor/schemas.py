"""Schemas del módulo de Actor."""

from datetime import datetime

from pydantic import BaseModel, Field


class ActorProfileWrite(BaseModel):
    """Definición contextual del Actor.

    ``knowledge_description`` describe qué sabe y qué rol tiene el Actor.
    ``entry_requirements`` describe qué se necesita para entrar. Son
    conceptos distintos y no se fusionan.
    """

    title: str = Field(min_length=1, max_length=200)
    knowledge_description: str = Field(min_length=1)
    entry_requirements: str = Field(min_length=1)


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
