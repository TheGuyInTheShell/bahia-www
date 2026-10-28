"""Schemas del índice de commits."""

from datetime import datetime

from pydantic import BaseModel


class CommitIndexRecordWrite(BaseModel):
    repo_ref: str
    commit_sha: str
    scope: str
    kind: str
    content_md: str
    content_hash: str
    operation_id: str = ""
    workspace_id: int | None = None
    categories: list[str] = []
    areas: list[str] = []
    paths: list[str] = []
    author_user_id: int = 0
    actor_profile_id: int | None = None
    index_status: str = "ready"


class CommitIndexRecordRead(BaseModel):
    id: int
    commit_sha: str
    kind: str
    scope: str
    repo_ref: str
    workspace_id: int | None = None
    operation_id: str = ""
    categories: list[str] = []
    areas: list[str] = []
    content_md: str
    content_hash: str
    paths: list[str] = []
    author_user_id: int = 0
    actor_profile_id: int | None = None
    index_status: str = "ready"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CommitIndexEmbeddingRead(BaseModel):
    """Fragmento listo para búsqueda, con su registro de commit."""

    id: int
    record_id: int
    chunk_id: str
    chunk_text_hash: str
    content_hash: str
    model_id: str
    model_version: str
    dimensions: int
    vector: list[float]
    status: str
    commit_sha: str
    kind: str
    scope: str
    repo_ref: str
    workspace_id: int | None = None
    content_md: str
    paths: list[str] = []
