"""Schemas del módulo de KnowledgeArea."""

from datetime import datetime

from pydantic import BaseModel, Field


class KnowledgeAreaWrite(BaseModel):
    slug: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    index_path: str = ""


class KnowledgeAreaRead(BaseModel):
    id: int
    slug: str
    title: str
    description: str
    index_path: str
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
