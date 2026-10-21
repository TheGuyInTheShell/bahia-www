"""Schemas del módulo de KnowledgeDocument."""

from datetime import datetime

from pydantic import BaseModel


class KnowledgeDocumentRead(BaseModel):
    id: int
    scope: str
    workspace_id: int | None = None
    area_id: int | None = None
    path: str
    git_repo_id: str
    head_commit: str
    content_hash: str
    index_status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class KnowledgeDocumentContent(BaseModel):
    """Documento Markdown global con su procedencia."""

    id: int
    path: str
    content: str
    head_commit: str
    content_hash: str
    index_status: str
