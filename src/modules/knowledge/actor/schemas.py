"""Contratos del perfil global de Actor para Knowledge."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeActorWrite(BaseModel):
    """Definición editable del Actor global, sin identidad controlada por cliente."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    knowledge_description: str = Field(min_length=1)


class KnowledgeActorRead(BaseModel):
    id: int
    user_id: int
    title: str
    knowledge_description: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
