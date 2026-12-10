"""Schemas del módulo de KnowledgeArea."""

from datetime import datetime

from pydantic import BaseModel, Field


class KnowledgeAreaWrite(BaseModel):
    category: str = Field(min_length=1, max_length=30)
    slug: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    description: str = ""


class KnowledgeAreaRead(BaseModel):
    id: int
    category: str
    slug: str
    title: str
    description: str
    index_path: str
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class KnowledgeAreaContext(BaseModel):
    category: str
    slug: str
    title: str
    description: str


class KnowledgeContext(BaseModel):
    version: str
    areas: list[KnowledgeAreaContext] = Field(default_factory=list)


class KnowledgeAreaBulkResult(BaseModel):
    created: list[KnowledgeAreaRead] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    failed: dict[str, str] = Field(default_factory=dict)
